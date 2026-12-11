"""
Central application configuration.

All configurable values are read from environment variables (optionally via a
.env file) so that no secrets or machine-specific paths are hard-coded.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _bool_env(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _int_env(name: str, default: int) -> int:
    val = os.getenv(name)
    if val is None or val.strip() == "":
        return default
    return int(val)


def _float_env(name: str, default: float) -> float:
    val = os.getenv(name)
    if val is None or val.strip() == "":
        return default
    return float(val)


@dataclass
class Settings:
    # --- Storage ---
    storage_root: Path = field(
        default_factory=lambda: Path(os.getenv("CLIPMINER_STORAGE_ROOT", "storage")).resolve()
    )

    # --- Database ---
    # Defaults to a sqlite file inside storage_root so that overriding
    # CLIPMINER_STORAGE_ROOT alone (e.g. in tests or a different environment)
    # keeps the DB and files together without also needing to set
    # CLIPMINER_DATABASE_URL. Set CLIPMINER_DATABASE_URL explicitly to point
    # anywhere else (or to switch to Postgres later).
    database_url: str = field(default="")  # resolved in __post_init__

    # --- Upload constraints ---
    max_upload_size_bytes: int = field(
        default_factory=lambda: _int_env("CLIPMINER_MAX_UPLOAD_MB", 2048) * 1024 * 1024
    )
    allowed_video_extensions: tuple[str, ...] = (".mp4", ".mov", ".mkv", ".webm")

    # --- Video length ---
    # Soft guidance only (Phase 0 decision: no hard cap unless technically necessary).
    # A value of 0 means "no enforced maximum".
    max_video_duration_seconds: int = field(
        default_factory=lambda: _int_env("CLIPMINER_MAX_DURATION_SECONDS", 0)
    )

    # --- YouTube ingestion ---
    youtube_download_enabled: bool = field(
        default_factory=lambda: _bool_env("CLIPMINER_YOUTUBE_ENABLED", True)
    )
    youtube_require_rights_confirmation: bool = field(
        default_factory=lambda: _bool_env("CLIPMINER_REQUIRE_RIGHTS_CONFIRMATION", True)
    )

    # --- External tools ---
    ffmpeg_binary: str = field(default_factory=lambda: os.getenv("CLIPMINER_FFMPEG_BIN", "ffmpeg"))
    ffprobe_binary: str = field(default_factory=lambda: os.getenv("CLIPMINER_FFPROBE_BIN", "ffprobe"))

    # --- LLM provider (Phase 3 — candidate detection) ---
    # "none" is the safe default: nothing accidentally calls an external API
    # (and incurs cost) unless explicitly configured. "anthropic" is the
    # first (and currently only) concrete provider implemented; new vendors
    # add a new provider module + a branch in api/deps.get_llm_provider,
    # never a change to CandidateDetector or the service layer.
    llm_provider: str = field(default_factory=lambda: os.getenv("CLIPMINER_LLM_PROVIDER", "none"))
    llm_api_key: str | None = field(default_factory=lambda: os.getenv("CLIPMINER_LLM_API_KEY"))
    llm_model: str = field(default_factory=lambda: os.getenv("CLIPMINER_LLM_MODEL", "claude-sonnet-5"))
    # 0.0 favors deterministic, repeatable candidate detection over creative
    # variation — configurable since a use case may want otherwise.
    llm_temperature: float = field(default_factory=lambda: _float_env("CLIPMINER_LLM_TEMPERATURE", 0.0))
    llm_max_tokens: int = field(default_factory=lambda: _int_env("CLIPMINER_LLM_MAX_TOKENS", 4096))

    # --- Transcription (Phase 2 — faster-whisper) ---
    # "small" is the locked Phase 2 default: a reasonable correctness/speed
    # tradeoff on CPU for development. Override via env for larger/smaller
    # models without a code change.
    whisper_model_size: str = field(
        default_factory=lambda: os.getenv("CLIPMINER_WHISPER_MODEL_SIZE", "small")
    )
    # CPU by default per Phase 2 decision (no GPU assumed for development).
    whisper_device: str = field(default_factory=lambda: os.getenv("CLIPMINER_WHISPER_DEVICE", "cpu"))
    # "default" lets ctranslate2 pick the best compute type it supports for
    # the configured device (e.g. int8 on CPU where available) rather than
    # us hard-coding one that may not be supported on every machine.
    whisper_compute_type: str = field(
        default_factory=lambda: os.getenv("CLIPMINER_WHISPER_COMPUTE_TYPE", "default")
    )
    whisper_cpu_threads: int = field(
        default_factory=lambda: _int_env("CLIPMINER_WHISPER_CPU_THREADS", 0)  # 0 = ctranslate2 default
    )
    # ISO 639-1 code to force a language, or None/unset for auto-detection
    # (Phase 2 default).
    whisper_language: str | None = field(
        default_factory=lambda: os.getenv("CLIPMINER_WHISPER_LANGUAGE") or None
    )
    # Where faster-whisper/huggingface_hub caches downloaded model weights.
    # Kept inside storage_root so a single CLIPMINER_STORAGE_ROOT override
    # (same pattern as database_url) is enough to relocate everything.
    whisper_model_download_root: Path = field(default=None)  # resolved in __post_init__

    # --- Creation (A1 — autonomous creation project foundation) ---
    # Default target audience bucket applied to a new CreationProject when the
    # caller doesn't specify one. Kept as a plain string, validated against the
    # AgeTarget enum in the creation service, so new buckets are an enum
    # addition rather than a config or schema change. See
    # docs/kids-shorts-workflow.md.
    default_age_target: str = field(
        default_factory=lambda: os.getenv("CLIPMINER_AGE_TARGET", "preschool")
    )

    # --- Creation (A3 — scene/storyboard limits) ---
    # The workflow document leaves exact scene limits open (§12), so they are
    # configuration, not architecture: changing these needs no code change.
    # scene_max_count bounds how many scenes a storyboard may contain (extra
    # scenes are dropped deterministically, keeping the first N).
    scene_max_count: int = field(
        default_factory=lambda: _int_env("CLIPMINER_SCENE_MAX_COUNT", 12)
    )
    # Advisory only — scene timing isn't final until composition (A6), so an
    # over-long estimate is logged rather than rejected.
    scene_max_duration_seconds: float = field(
        default_factory=lambda: _float_env("CLIPMINER_SCENE_MAX_DURATION_SECONDS", 120.0)
    )

    # --- Creation (A4 — visual assets) ---
    # Provider-neutral. No vendor is implemented yet (the vendor choice is an
    # open question), so this stays "none" and the app runs with no visual
    # provider at all; A4 then reports a clean configuration error.
    visual_provider: str = field(
        default_factory=lambda: os.getenv("CLIPMINER_VISUAL_PROVIDER", "none")
    )
    # Vertical short-form video is the product target. Aspect ratio and
    # dimensions are provider-neutral and overridable; composition/cropping is
    # A6's job, not A4's.
    visual_aspect_ratio: str = field(
        default_factory=lambda: os.getenv("CLIPMINER_VISUAL_ASPECT_RATIO", "9:16")
    )
    visual_width: int = field(default_factory=lambda: _int_env("CLIPMINER_VISUAL_WIDTH", 1080))
    visual_height: int = field(default_factory=lambda: _int_env("CLIPMINER_VISUAL_HEIGHT", 1920))

    def __post_init__(self) -> None:
        env_db_url = os.getenv("CLIPMINER_DATABASE_URL")
        if env_db_url:
            self.database_url = env_db_url
        elif not self.database_url:
            db_path = self.storage_root / "clipminer.db"
            self.database_url = f"sqlite:///{db_path}"

        env_model_root = os.getenv("CLIPMINER_WHISPER_MODEL_DIR")
        if env_model_root:
            self.whisper_model_download_root = Path(env_model_root).resolve()
        elif not self.whisper_model_download_root:
            self.whisper_model_download_root = self.storage_root / "models" / "whisper"

    # --- Creation (A5 — narration) ---
    # Provider-neutral; no TTS vendor is implemented or selected yet, so this
    # stays "none" and the app runs with no narration provider at all.
    narration_provider: str = field(
        default_factory=lambda: os.getenv("CLIPMINER_NARRATION_PROVIDER", "none")
    )
    narration_language: str = field(
        default_factory=lambda: os.getenv("CLIPMINER_NARRATION_LANGUAGE", "en")
    )
    narration_format: str = field(
        default_factory=lambda: os.getenv("CLIPMINER_NARRATION_FORMAT", "wav")
    )
    narration_sample_rate: int = field(
        default_factory=lambda: _int_env("CLIPMINER_NARRATION_SAMPLE_RATE", 48000)
    )
    narration_channels: int = field(
        default_factory=lambda: _int_env("CLIPMINER_NARRATION_CHANNELS", 1)
    )
    # Blank = use the age-appropriate default voice reference.
    narration_voice: str = field(
        default_factory=lambda: os.getenv("CLIPMINER_NARRATION_VOICE", "")
    )

    # --- Creation (A6 — composition) ---
    # Canvas/fps reuse the A4 visual settings above (no duplicate config);
    # these three are genuinely A6-specific. All provider/renderer neutral.
    #
    # Used only when a scene has neither usable narration duration nor its own
    # resolved start/end timing (A3 leaves those null until composition).
    composition_fallback_duration_seconds: float = field(
        default_factory=lambda: _float_env("CLIPMINER_COMPOSITION_FALLBACK_DURATION_SECONDS", 3.0)
    )
    # Deterministic simple cut between scenes (no fades/wipes in A6).
    composition_default_transition: str = field(
        default_factory=lambda: os.getenv("CLIPMINER_COMPOSITION_DEFAULT_TRANSITION", "cut")
    )
    composition_fps: float = field(
        default_factory=lambda: _float_env("CLIPMINER_COMPOSITION_FPS", 30.0)
    )

    def ensure_storage_dirs(self) -> None:
        (self.storage_root / "uploads").mkdir(parents=True, exist_ok=True)
        (self.storage_root / "downloads").mkdir(parents=True, exist_ok=True)
        (self.storage_root / "clips").mkdir(parents=True, exist_ok=True)
        (self.storage_root / "audio").mkdir(parents=True, exist_ok=True)
        (self.storage_root / "narration").mkdir(parents=True, exist_ok=True)
        self.whisper_model_download_root.mkdir(parents=True, exist_ok=True)


settings = Settings()
