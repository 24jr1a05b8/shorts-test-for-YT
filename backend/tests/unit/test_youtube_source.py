from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.pipeline.ingestion.errors import (
    DownloadFailedError,
    InvalidYouTubeUrlError,
    RightsConfirmationRequiredError,
)
from app.pipeline.ingestion.youtube import YouTubeSource


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ",
        "http://youtube.com/watch?v=dQw4w9WgXcQ",
        "https://m.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/shorts/dQw4w9WgXcQ",
    ],
)
def test_valid_youtube_urls_pass_validation(url):
    source = YouTubeSource(rights_confirmed=True)
    source.validate(url)  # should not raise


@pytest.mark.parametrize(
    "url",
    [
        "not a url",
        "https://vimeo.com/12345",
        "https://example.com/watch?v=dQw4w9WgXcQ",
        "ftp://youtube.com/watch?v=dQw4w9WgXcQ",
    ],
)
def test_invalid_youtube_urls_rejected(url):
    source = YouTubeSource(rights_confirmed=True)
    with pytest.raises(InvalidYouTubeUrlError):
        source.validate(url)


def test_missing_rights_confirmation_rejected():
    source = YouTubeSource(rights_confirmed=False)
    with pytest.raises(RightsConfirmationRequiredError):
        source.validate("https://www.youtube.com/watch?v=dQw4w9WgXcQ")


def test_fetch_wraps_downloader_failures():
    """A yt-dlp failure (private/removed/region-locked video, network error,
    etc.) must surface as our own DownloadFailedError, never a raw
    yt-dlp/urllib exception."""
    source = YouTubeSource(rights_confirmed=True)

    mock_ydl_instance = MagicMock()
    mock_ydl_instance.extract_info.side_effect = RuntimeError("simulated network failure")

    mock_ydl_context = MagicMock()
    mock_ydl_context.__enter__.return_value = mock_ydl_instance

    mock_yt_dlp_module = MagicMock()
    mock_yt_dlp_module.YoutubeDL.return_value = mock_ydl_context

    with patch.dict("sys.modules", {"yt_dlp": mock_yt_dlp_module}):
        with pytest.raises(DownloadFailedError):
            source.fetch("https://www.youtube.com/watch?v=dQw4w9WgXcQ", destination_dir=__import__("pathlib").Path("/tmp"))
