from __future__ import annotations

import pytest

from app.pipeline.ingestion.errors import (
    FileNotFoundOrUnreadableError,
    FileTooLargeError,
    UnsupportedFormatError,
)
from app.pipeline.ingestion.upload import LocalUploadSource


def test_validate_accepts_supported_extension(valid_video_path):
    source = LocalUploadSource()
    source.validate(str(valid_video_path))  # should not raise


def test_validate_rejects_unsupported_extension(unsupported_file_path):
    source = LocalUploadSource()
    with pytest.raises(UnsupportedFormatError):
        source.validate(str(unsupported_file_path))


def test_validate_rejects_missing_file(tmp_storage_dir):
    source = LocalUploadSource()
    with pytest.raises(FileNotFoundOrUnreadableError):
        source.validate(str(tmp_storage_dir / "nope.mp4"))


def test_validate_rejects_empty_file(tmp_storage_dir):
    empty = tmp_storage_dir / "empty.mp4"
    empty.write_bytes(b"")
    source = LocalUploadSource()
    with pytest.raises(FileNotFoundOrUnreadableError):
        source.validate(str(empty))


def test_validate_rejects_oversized_file(tmp_storage_dir, monkeypatch):
    from app.core import config as config_module

    big_file = tmp_storage_dir / "big.mp4"
    big_file.write_bytes(b"0" * 1024)

    monkeypatch.setattr(config_module.settings, "max_upload_size_bytes", 100)
    source = LocalUploadSource()
    with pytest.raises(FileTooLargeError):
        source.validate(str(big_file))
