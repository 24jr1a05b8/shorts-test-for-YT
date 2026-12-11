"""
Video metadata extraction using ffprobe.

Kept isolated from the rest of ingestion so it can be unit-tested against
real (small) fixture files without needing network access or YouTube.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.core.config import settings
from app.core.logging import get_logger
from app.pipeline.ingestion.errors import (
    CorruptVideoError,
    FfmpegNotAvailableError,
    FileNotFoundOrUnreadableError,
    MetadataExtractionError,
    NoAudioTrackError,
)

logger = get_logger(__name__)


@dataclass(frozen=True)
class VideoMetadata:
    duration_seconds: float
    width: int
    height: int
    fps: float
    video_codec: str
    has_audio: bool
    file_size_bytes: int


def ensure_ffmpeg_available() -> None:
    if shutil.which(settings.ffmpeg_binary) is None or shutil.which(settings.ffprobe_binary) is None:
        raise FfmpegNotAvailableError(
            "ffmpeg/ffprobe were not found on this machine. Install FFmpeg and "
            "ensure it is on PATH (or set CLIPMINER_FFMPEG_BIN / CLIPMINER_FFPROBE_BIN)."
        )


def _run_ffprobe(path: Path) -> dict:
    cmd = [
        settings.ffprobe_binary,
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=60, check=False
        )
    except FileNotFoundError as exc:
        raise FfmpegNotAvailableError(f"Could not execute ffprobe: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise MetadataExtractionError("ffprobe timed out inspecting the file.") from exc

    if result.returncode != 0:
        logger.warning("ffprobe failed for %s: %s", path, result.stderr.strip())
        raise CorruptVideoError(
            "The video file could not be read by ffprobe. It may be corrupt or "
            "not a valid video container."
        )

    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise MetadataExtractionError("ffprobe returned output that could not be parsed.") from exc


def _parse_fps(rate_str: str) -> float:
    """ffprobe reports frame rate as 'num/den' (e.g. '30000/1001')."""
    try:
        if "/" in rate_str:
            num, den = rate_str.split("/")
            den_f = float(den)
            return float(num) / den_f if den_f else 0.0
        return float(rate_str)
    except (ValueError, ZeroDivisionError):
        return 0.0


def extract_metadata(path: Path) -> VideoMetadata:
    """
    Extract duration, resolution, fps, codec, audio presence, and file size
    from a local video file.

    Raises FileNotFoundOrUnreadableError, CorruptVideoError,
    MetadataExtractionError, or NoAudioTrackError as appropriate.
    """
    ensure_ffmpeg_available()

    if not path.exists() or not path.is_file():
        raise FileNotFoundOrUnreadableError(f"File not found: {path}")

    probe = _run_ffprobe(path)

    streams = probe.get("streams", [])
    fmt = probe.get("format", {})

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    if video_stream is None:
        raise CorruptVideoError("No video stream found in the file.")

    duration_raw = fmt.get("duration") or video_stream.get("duration")
    if duration_raw is None:
        raise MetadataExtractionError("Could not determine video duration.")

    try:
        duration_seconds = float(duration_raw)
    except ValueError as exc:
        raise MetadataExtractionError("Video duration was not a valid number.") from exc

    if duration_seconds <= 0:
        raise MetadataExtractionError("Video reported a non-positive duration.")

    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)
    if width <= 0 or height <= 0:
        raise CorruptVideoError("Video stream is missing valid width/height.")

    fps = _parse_fps(video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate") or "0")
    video_codec = video_stream.get("codec_name", "unknown")

    has_audio = audio_stream is not None
    if not has_audio:
        # Not fatal for ingestion (Phase 1 stores the fact), but transcription
        # in Phase 2 will need audio — surface this clearly now rather than
        # failing mysteriously two phases later.
        logger.info("Video %s has no audio track.", path)

    file_size_bytes = path.stat().st_size

    return VideoMetadata(
        duration_seconds=duration_seconds,
        width=width,
        height=height,
        fps=fps,
        video_codec=video_codec,
        has_audio=has_audio,
        file_size_bytes=file_size_bytes,
    )


def raise_if_no_audio(metadata: VideoMetadata) -> None:
    """Optional strict check — not called by default in Phase 1 (a silent
    video is still a valid, storable asset), but exposed for callers/tests
    that want to enforce it."""
    if not metadata.has_audio:
        raise NoAudioTrackError("The video file does not contain an audio track.")
