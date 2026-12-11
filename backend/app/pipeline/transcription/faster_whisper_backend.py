"""
faster-whisper implementation of TranscriptionBackend.

This is the ONLY module in the codebase allowed to import `faster_whisper`.
`TranscriptionService` and everything downstream only ever sees
`TranscriptionBackend` / `TranscriptionResult` (app/pipeline/transcription/backend.py).
"""
from __future__ import annotations

import time
from pathlib import Path
from threading import Lock

from app.core.config import settings
from app.core.logging import get_logger
from app.pipeline.transcription.backend import TranscriptionBackend, TranscriptionResult
from app.pipeline.transcription.errors import ModelLoadError, TranscriptionBackendError
from app.pipeline.transcription.normalize import normalize_segments

logger = get_logger(__name__)

# Loading a Whisper model is expensive (seconds, and a real download on first
# use). Cache loaded models by their exact configuration so repeated CLI/API
# calls in the same process reuse one instance instead of reloading per call.
_MODEL_CACHE: dict[tuple[str, str, str, int, str], object] = {}
_MODEL_CACHE_LOCK = Lock()


def _model_cache_key(model_size: str, device: str, compute_type: str, cpu_threads: int) -> tuple:
    return (model_size, device, compute_type, cpu_threads, str(settings.whisper_model_download_root))


def _load_model(model_size: str, device: str, compute_type: str, cpu_threads: int):
    key = _model_cache_key(model_size, device, compute_type, cpu_threads)
    with _MODEL_CACHE_LOCK:
        if key in _MODEL_CACHE:
            return _MODEL_CACHE[key]

        try:
            # Imported lazily so importing this module (and thus the rest of
            # the transcription package) never fails/slows down just because
            # faster-whisper isn't installed in an environment that doesn't
            # need it (e.g. a pure ingestion-only deployment).
            from faster_whisper import WhisperModel
        except ImportError as exc:  # pragma: no cover - environment issue, not a code path we unit test
            raise ModelLoadError(
                "faster-whisper is not installed. Run `pip install -r requirements.txt`."
            ) from exc

        logger.info(
            "Loading faster-whisper model size=%s device=%s compute_type=%s cpu_threads=%s",
            model_size, device, compute_type, cpu_threads,
        )
        try:
            model = WhisperModel(
                model_size,
                device=device,
                compute_type=compute_type,
                cpu_threads=cpu_threads,
                download_root=str(settings.whisper_model_download_root),
            )
        except Exception as exc:
            raise ModelLoadError(
                f"Failed to load Whisper model '{model_size}' (device={device}, "
                f"compute_type={compute_type}): {exc}"
            ) from exc

        _MODEL_CACHE[key] = model
        return model


class FasterWhisperBackend(TranscriptionBackend):
    """
    TranscriptionBackend backed by faster-whisper, running locally.

    Configuration (model size, device, compute type, cpu threads) comes from
    `app.core.config.settings` by default but can be overridden per instance
    — useful for tests, or for a future "use a bigger model for this one
    video" API parameter.
    """

    def __init__(
        self,
        model_size: str | None = None,
        device: str | None = None,
        compute_type: str | None = None,
        cpu_threads: int | None = None,
    ):
        self.model_size = model_size or settings.whisper_model_size
        self.device = device or settings.whisper_device
        self.compute_type = compute_type or settings.whisper_compute_type
        self.cpu_threads = settings.whisper_cpu_threads if cpu_threads is None else cpu_threads

    def transcribe(self, audio_path: Path, language: str | None = None) -> TranscriptionResult:
        model = _load_model(self.model_size, self.device, self.compute_type, self.cpu_threads)

        started_at = time.perf_counter()
        try:
            raw_segments, info = model.transcribe(
                str(audio_path),
                language=language,
                beam_size=5,
            )
            # faster-whisper returns a lazy generator; materialize it now so
            # the elapsed-time measurement below includes the actual decode
            # work, not just model setup.
            raw_segments = list(raw_segments)
        except Exception as exc:
            raise TranscriptionBackendError(
                f"faster-whisper failed to transcribe {audio_path.name}: {exc}"
            ) from exc
        elapsed = time.perf_counter() - started_at

        segments = normalize_segments(raw_segments)

        detected_language = getattr(info, "language", None) or language or "unknown"
        duration = float(getattr(info, "duration", 0.0) or 0.0)

        logger.info(
            "Transcribed %s: language=%s duration=%.1fs segments=%d elapsed=%.1fs",
            audio_path.name, detected_language, duration, len(segments), elapsed,
        )

        return TranscriptionResult(
            language=detected_language,
            duration_seconds=duration,
            segments=segments,
            model_size=self.model_size,
            device=self.device,
            compute_type=self.compute_type,
            transcription_seconds=elapsed,
        )
