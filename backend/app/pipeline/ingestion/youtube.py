"""
YouTube ingestion source.

Uses yt-dlp to download a video the user has confirmed they have rights to
process (Phase 0 decision, Section 1 / master doc Section 15). This module
must never attempt to bypass DRM, authentication walls, or age/region
restrictions — if yt-dlp cannot obtain the video through normal means, that
is treated as a download failure, not a problem to route around.
"""
from __future__ import annotations

import re
import uuid
from pathlib import Path

from app.core.config import settings
from app.core.logging import get_logger
from app.pipeline.ingestion.base import IngestedFile, IngestionSource
from app.pipeline.ingestion.errors import (
    DownloadFailedError,
    InvalidYouTubeUrlError,
    RightsConfirmationRequiredError,
)

logger = get_logger(__name__)

_YOUTUBE_URL_RE = re.compile(
    r"^https?://(www\.|m\.)?(youtube\.com/watch\?v=|youtu\.be/|youtube\.com/shorts/)"
    r"[A-Za-z0-9_\-]{6,}",
    re.IGNORECASE,
)


class YouTubeSource(IngestionSource):
    def __init__(self, rights_confirmed: bool = False):
        # The caller (API layer) is responsible for collecting this
        # confirmation from the user before ingestion is attempted.
        self.rights_confirmed = rights_confirmed

    def validate(self, reference: str) -> None:
        if not _YOUTUBE_URL_RE.match(reference.strip()):
            raise InvalidYouTubeUrlError(
                "The provided URL does not look like a valid YouTube video URL."
            )

        if settings.youtube_require_rights_confirmation and not self.rights_confirmed:
            raise RightsConfirmationRequiredError(
                "You must confirm you have the rights to process this externally "
                "hosted content before it can be downloaded."
            )

        if not settings.youtube_download_enabled:
            raise DownloadFailedError("YouTube ingestion is currently disabled on this server.")

    def fetch(self, reference: str, destination_dir: Path) -> IngestedFile:
        self.validate(reference)

        try:
            import yt_dlp  # imported lazily so the rest of the app works even
            # if yt-dlp is not installed / needs an update independently.
        except ImportError as exc:
            raise DownloadFailedError(
                "yt-dlp is not installed. Install it to enable YouTube ingestion."
            ) from exc

        destination_dir.mkdir(parents=True, exist_ok=True)
        file_id = uuid.uuid4().hex
        output_template = str(destination_dir / f"{file_id}.%(ext)s")

        ydl_opts = {
            "outtmpl": output_template,
            "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            "merge_output_format": "mp4",
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            # Explicitly do not configure cookies, authentication bypass, or
            # any option intended to circumvent access restrictions.
        }

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(reference, download=True)
        except Exception as exc:  # yt-dlp raises its own broad exception types
            logger.warning("YouTube download failed for %s: %s", reference, exc)
            raise DownloadFailedError(
                "Could not download this video. It may be private, region-locked, "
                "removed, or otherwise inaccessible."
            ) from exc

        downloaded_path = Path(ydl.prepare_filename(info)).with_suffix(".mp4")
        if not downloaded_path.exists():
            # Fall back to scanning the destination dir for the produced file id,
            # since merge_output_format can change the final extension/path.
            candidates = list(destination_dir.glob(f"{file_id}.*"))
            if not candidates:
                raise DownloadFailedError("Download appeared to succeed but no output file was found.")
            downloaded_path = candidates[0]

        title = info.get("title", reference)
        return IngestedFile(
            local_path=downloaded_path,
            original_filename=f"{title}{downloaded_path.suffix}",
            source_reference=reference,
        )
