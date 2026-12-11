from __future__ import annotations

import shutil

from app.models.video_asset import AssetStatus, SourceType
from app.pipeline.ingestion.service import IngestionService


def test_ingest_upload_success(db_session, storage, valid_video_path, tmp_storage_dir):
    # Simulate the API layer having written the upload to a temp path.
    temp_copy = tmp_storage_dir / "incoming.mp4"
    shutil.copy(valid_video_path, temp_copy)

    service = IngestionService(storage=storage, session=db_session)
    asset = service.ingest_upload(temp_file_path=str(temp_copy), original_filename="my_podcast.mp4")

    assert asset.status == AssetStatus.READY
    assert asset.source_type == SourceType.UPLOAD
    assert asset.duration_seconds is not None
    assert asset.width == 320
    assert asset.has_audio is True
    assert asset.local_path is not None
    assert storage.exists(asset.local_path)


def test_ingest_upload_unsupported_format_marks_failed(db_session, storage, unsupported_file_path):
    service = IngestionService(storage=storage, session=db_session)
    asset = service.ingest_upload(
        temp_file_path=str(unsupported_file_path), original_filename="notes.txt"
    )

    assert asset.status == AssetStatus.FAILED
    assert asset.error_code == "unsupported_format"
    assert asset.error_message is not None


def test_ingest_upload_corrupt_file_marks_failed(db_session, storage, corrupt_video_path):
    service = IngestionService(storage=storage, session=db_session)
    asset = service.ingest_upload(
        temp_file_path=str(corrupt_video_path), original_filename="broken.mp4"
    )

    assert asset.status == AssetStatus.FAILED
    assert asset.error_code == "corrupt_video"


def test_ingest_youtube_without_rights_confirmation_marks_failed(db_session, storage):
    service = IngestionService(storage=storage, session=db_session)
    asset = service.ingest_youtube(
        url="https://www.youtube.com/watch?v=dQw4w9WgXcQ", rights_confirmed=False
    )

    assert asset.status == AssetStatus.FAILED
    assert asset.error_code == "rights_confirmation_required"


def test_ingest_youtube_invalid_url_marks_failed(db_session, storage):
    service = IngestionService(storage=storage, session=db_session)
    asset = service.ingest_youtube(url="not-a-url", rights_confirmed=True)

    assert asset.status == AssetStatus.FAILED
    assert asset.error_code == "invalid_youtube_url"
