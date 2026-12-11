"""
Audio extraction for transcription.

Extracts a Whisper-friendly audio file (16kHz mono PCM WAV — the format
faster-whisper/ctranslate2 expects internally, so this is the only
conversion needed and nothing gets decoded twice) from a `VideoAsset` and
stores it through the existing `StorageBackend`, mirroring how Phase 1
stores uploaded/downloaded video files.

This module only knows about ffmpeg and the storage backend — it has no
knowledge of Whisper, matching the same isolation principle Phase 1 used for
`metadata.py`.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from app.core.config import settings
from app.core.logging import get_logger
from app.models.video_asset import VideoAsset
from app.pipeline.transcription.errors import (
    AudioExtractionError,
    FfmpegNotAvailableError,
    NoAudioInVideoError,
)
from app.storage.base import StorageBackend

logger = get_logger(__name__)

AUDIO_SUBDIR = "audio"
# Whisper's native internal sample rate; extracting at this rate avoids an
# extra resample step inside faster-whisper.
TARGET_SAMPLE_RATE_HZ = 16_000


def _ensure_ffmpeg_available() -> None:
    if shutil.which(settings.ffmpeg_binary) is None:
        raise FfmpegNotAvailableError(
            "ffmpeg was not found on this machine. Install FFmpeg and ensure it "
            "is on PATH (or set CLIPMINER_FFMPEG_BIN)."
        )
    if shutil.which(settings.ffprobe_binary) is None:
        raise FfmpegNotAvailableError(
            "ffprobe was not found on this machine. Install FFmpeg (which "
            "includes ffprobe) and ensure it is on PATH (or set "
            "CLIPMINER_FFPROBE_BIN)."
        )


def audio_relative_path(video_asset: VideoAsset) -> str:
    """The deterministic storage-relative path for a video's extracted audio.
    Deterministic on video_asset_id so re-running transcription reuses the
    same file instead of duplicating it."""
    return str(Path(AUDIO_SUBDIR) / f"{video_asset.id}.wav")


def _has_audio_stream(source_path: Path) -> bool:
    """
    Probe `source_path` for at least one audio stream via ffprobe, mirroring
    the check Phase 1 does in app/pipeline/ingestion/metadata.py.

    This is checked up front rather than relying solely on ffmpeg's
    extraction exit code: when a source has no audio stream at all, `ffmpeg
    -vn` fails with a nonzero exit code (there's nothing to write to the
    output), which is indistinguishable from a genuine extraction failure
    unless we check for "no audio" first.
    """
    cmd = [
        settings.ffprobe_binary,
        "-v", "error",
        "-select_streams", "a",
        "-show_entries", "stream=index",
        "-of", "csv=p=0",
        str(source_path),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    except FileNotFoundError as exc:
        raise FfmpegNotAvailableError(f"Could not execute ffprobe: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise AudioExtractionError("ffprobe timed out inspecting the file.") from exc

    if result.returncode != 0:
        logger.warning("ffprobe failed for %s: %s", source_path, result.stderr.strip())
        raise AudioExtractionError(
            "The video file could not be inspected by ffprobe. It may be corrupt."
        )

    return bool(result.stdout.strip())


def extract_audio(video_asset: VideoAsset, storage: StorageBackend) -> str:
    """
    Extract mono 16kHz WAV audio from `video_asset` and store it via
    `storage`. Returns the storage-relative path.

    Idempotent: if the audio file already exists in storage for this asset,
    it is reused rather than re-extracted.

    Raises:
        FfmpegNotAvailableError: ffmpeg is not installed / not on PATH.
        AudioExtractionError: the video has no local file, ffmpeg failed, or
            produced an empty/unusable audio file.
    """
    target_relative_path = audio_relative_path(video_asset)
    if storage.exists(target_relative_path):
        logger.info("Reusing existing extracted audio for asset %s.", video_asset.id)
        return target_relative_path

    if not video_asset.local_path:
        raise AudioExtractionError(
            f"VideoAsset {video_asset.id} has no local_path; ingestion may not be complete."
        )

    _ensure_ffmpeg_available()

    source_path = storage.resolve(video_asset.local_path)
    if not source_path.exists():
        raise AudioExtractionError(f"Source video file not found on disk: {source_path}")

    if not _has_audio_stream(source_path):
        # Check before invoking ffmpeg's extraction pass: ffmpeg -vn against
        # a source with no audio stream exits nonzero with nothing usable to
        # write, which would otherwise be indistinguishable from a real
        # extraction failure.
        raise NoAudioInVideoError(
            "The source video has no audio stream — nothing to transcribe."
        )

    with tempfile.TemporaryDirectory(prefix="clipminer_audio_") as tmp_dir:
        tmp_output = Path(tmp_dir) / f"{video_asset.id}.wav"
        cmd = [
            settings.ffmpeg_binary,
            "-y",  # overwrite temp output without prompting
            "-i", str(source_path),
            "-vn",  # drop video stream — we only want audio
            "-acodec", "pcm_s16le",
            "-ar", str(TARGET_SAMPLE_RATE_HZ),
            "-ac", "1",
            str(tmp_output),
        ]

        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=600, check=False)
        except FileNotFoundError as exc:
            raise FfmpegNotAvailableError(f"Could not execute ffmpeg: {exc}") from exc
        except subprocess.TimeoutExpired as exc:
            raise AudioExtractionError("ffmpeg timed out extracting audio.") from exc

        if result.returncode != 0:
            logger.warning("ffmpeg audio extraction failed for %s: %s", video_asset.id, result.stderr.strip())
            raise AudioExtractionError(
                "ffmpeg failed to extract audio from the video. It may have no "
                "audio stream, or the file may be corrupt."
            )

        if not tmp_output.exists() or tmp_output.stat().st_size <= 44:  # 44 bytes = bare WAV header, no samples
            # Belt-and-suspenders fallback: the ffprobe check above should
            # already have caught a truly audio-less source. This covers the
            # rarer case of an audio stream that ffmpeg decodes to zero
            # samples (e.g. a zero-duration or malformed audio track).
            raise NoAudioInVideoError(
                "ffmpeg produced no usable audio output for this video."
            )

        stored_relative_path = storage.save_file(
            source_path=str(tmp_output), subdir=AUDIO_SUBDIR, filename=f"{video_asset.id}.wav"
        )

    return stored_relative_path
