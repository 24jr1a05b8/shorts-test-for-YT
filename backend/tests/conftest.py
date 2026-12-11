from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.storage.base import LocalStorageBackend

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture()
def tmp_storage_dir():
    d = tempfile.mkdtemp(prefix="clipminer_test_storage_")
    yield Path(d)
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture()
def storage(tmp_storage_dir):
    return LocalStorageBackend(root=tmp_storage_dir)


@pytest.fixture()
def db_session():
    """An isolated in-memory SQLite DB per test."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()


@pytest.fixture()
def valid_video_path():
    return FIXTURES_DIR / "sample_valid.mp4"


@pytest.fixture()
def no_audio_video_path():
    return FIXTURES_DIR / "sample_no_audio.mp4"


@pytest.fixture()
def corrupt_video_path():
    return FIXTURES_DIR / "sample_corrupt.mp4"


@pytest.fixture()
def unsupported_file_path():
    return FIXTURES_DIR / "sample_unsupported.txt"
