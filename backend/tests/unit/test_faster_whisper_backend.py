from __future__ import annotations

import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app.pipeline.transcription import faster_whisper_backend as fwb
from app.pipeline.transcription.errors import ModelLoadError, TranscriptionBackendError
from app.pipeline.transcription.faster_whisper_backend import FasterWhisperBackend


class _FakeInfo:
    def __init__(self, language="en", duration=12.5):
        self.language = language
        self.duration = duration


class _FakeSegment:
    def __init__(self, start, end, text):
        self.start = start
        self.end = end
        self.text = text


@pytest.fixture(autouse=True)
def clear_model_cache():
    # The backend caches loaded models at module level keyed by config;
    # clear it before/after each test so tests don't leak state into
    # each other via the cache.
    fwb._MODEL_CACHE.clear()
    yield
    fwb._MODEL_CACHE.clear()


def test_transcribe_success_returns_normalized_result(monkeypatch):
    fake_model = MagicMock()
    fake_model.transcribe.return_value = (
        [_FakeSegment(0.0, 1.0, "hello"), _FakeSegment(1.0, 2.0, "world")],
        _FakeInfo(language="en", duration=2.0),
    )
    monkeypatch.setattr(fwb, "_load_model", lambda *a, **kw: fake_model)

    backend = FasterWhisperBackend(model_size="tiny", device="cpu", compute_type="int8")
    result = backend.transcribe(Path("/tmp/fake_audio.wav"), language="en")

    assert result.language == "en"
    assert result.duration_seconds == 2.0
    assert [s.text for s in result.segments] == ["hello", "world"]
    assert result.model_size == "tiny"
    assert result.device == "cpu"
    assert result.compute_type == "int8"
    assert result.transcription_seconds >= 0.0
    fake_model.transcribe.assert_called_once()
    _, kwargs = fake_model.transcribe.call_args
    assert kwargs["language"] == "en"


def test_transcribe_auto_detect_language_when_none_passed(monkeypatch):
    fake_model = MagicMock()
    fake_model.transcribe.return_value = ([], _FakeInfo(language="fr", duration=5.0))
    monkeypatch.setattr(fwb, "_load_model", lambda *a, **kw: fake_model)

    backend = FasterWhisperBackend()
    result = backend.transcribe(Path("/tmp/fake_audio.wav"), language=None)

    assert result.language == "fr"
    assert result.segments == []


def test_transcribe_empty_segments_is_valid_empty_transcript(monkeypatch):
    fake_model = MagicMock()
    fake_model.transcribe.return_value = ([], _FakeInfo(language="en", duration=0.0))
    monkeypatch.setattr(fwb, "_load_model", lambda *a, **kw: fake_model)

    backend = FasterWhisperBackend()
    result = backend.transcribe(Path("/tmp/fake_audio.wav"))

    assert result.segments == []
    assert result.duration_seconds == 0.0


def test_transcribe_wraps_backend_exception(monkeypatch):
    fake_model = MagicMock()
    fake_model.transcribe.side_effect = RuntimeError("decoder exploded")
    monkeypatch.setattr(fwb, "_load_model", lambda *a, **kw: fake_model)

    backend = FasterWhisperBackend()
    with pytest.raises(TranscriptionBackendError) as exc_info:
        backend.transcribe(Path("/tmp/fake_audio.wav"))

    # No raw exception type/traceback text should be the only thing surfaced —
    # it must be our domain exception with a readable message.
    assert "decoder exploded" in exc_info.value.message


def test_load_model_wraps_constructor_failure(monkeypatch):
    fake_module = types.SimpleNamespace()

    class ExplodingWhisperModel:
        def __init__(self, *a, **kw):
            raise RuntimeError("no such model size")

    fake_module.WhisperModel = ExplodingWhisperModel
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_module)

    with pytest.raises(ModelLoadError):
        fwb._load_model("bogus-size", "cpu", "default", 0)


def test_load_model_wraps_missing_dependency(monkeypatch):
    # Simulate `from faster_whisper import WhisperModel` failing because the
    # package isn't installed.
    monkeypatch.setitem(sys.modules, "faster_whisper", None)

    with pytest.raises(ModelLoadError):
        fwb._load_model("small", "cpu", "default", 0)


def test_load_model_caches_by_config(monkeypatch):
    calls = []

    class RecordingWhisperModel:
        def __init__(self, model_size, device, compute_type, cpu_threads, download_root):
            calls.append((model_size, device, compute_type, cpu_threads))

    fake_module = types.SimpleNamespace(WhisperModel=RecordingWhisperModel)
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_module)

    m1 = fwb._load_model("small", "cpu", "default", 0)
    m2 = fwb._load_model("small", "cpu", "default", 0)

    assert m1 is m2
    assert len(calls) == 1
