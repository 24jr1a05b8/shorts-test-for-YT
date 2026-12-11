"""
LLM-backed CandidateDetector.

Talks only to `LLMProvider` (never a vendor SDK/HTTP client directly) and to
`normalize.py`. Knows nothing about ffmpeg, faster-whisper, file paths, or
HTTP request objects — matches the isolation principle
`FasterWhisperBackend` established for transcription (Phase 2).
"""
from __future__ import annotations

import json

from app.core.logging import get_logger
from app.pipeline.candidates.detector import (
    CandidateDetectionResult,
    CandidateDetector,
    TranscriptInput,
)
from app.pipeline.candidates.errors import InvalidCandidateOutputError, LLMDetectionFailedError
from app.pipeline.candidates.normalize import normalize_candidates
from app.pipeline.llm.errors import LLMError
from app.pipeline.llm.provider import LLMProvider

logger = get_logger(__name__)

SYSTEM_PROMPT = """You are an expert short-form video editor identifying the strongest standalone \
moments in a long-form video transcript, for repurposing as short clips (e.g. YouTube \
Shorts, Instagram Reels, TikTok).

You will be given a timestamped transcript, one line per segment in the form \
"[start-end] text". Identify between 3 and 12 candidate moments. Each candidate must:
- Use only start_time/end_time values that fall within the transcript's own timestamp \
range — never invent a time outside it.
- Represent a self-contained moment: prefer not to start or end mid-sentence.
- Be roughly 15 to 90 seconds long.

Respond with ONLY a JSON array (no prose, no markdown code fences) where each element is \
an object with exactly these keys:
  "start_time": number, seconds
  "end_time": number, seconds
  "title": short string, a hook/title for the moment
  "transcript_excerpt": string, what is said in this window (your best summary of it —
      the system will replace this with the exact transcript text for the window, so
      approximate wording is fine)
  "reason": string, why this moment works as a standalone short
  "confidence": number between 0 and 1

Return an empty JSON array [] if no strong candidates exist. Do not invent content that \
is not present in the transcript."""


def _format_transcript(transcript: TranscriptInput) -> str:
    return "\n".join(
        f"[{seg.start_time:.2f}-{seg.end_time:.2f}] {seg.text}" for seg in transcript.segments
    )


def _parse_json_array(raw_text: str) -> list:
    text = raw_text.strip()
    if text.startswith("```"):
        # Tolerate a markdown fence despite the system prompt asking for none.
        text = text.strip("`").strip()
        if text.lower().startswith("json"):
            text = text[4:].strip()

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise InvalidCandidateOutputError(f"LLM output was not valid JSON: {exc}") from exc

    if not isinstance(parsed, list):
        raise InvalidCandidateOutputError(
            f"Expected a JSON array of candidates, got {type(parsed).__name__}."
        )
    return parsed


class LLMCandidateDetector(CandidateDetector):
    def __init__(self, provider: LLMProvider, temperature: float = 0.0, max_tokens: int = 4096):
        self.provider = provider
        self.temperature = temperature
        self.max_tokens = max_tokens

    def detect(self, transcript: TranscriptInput) -> CandidateDetectionResult:
        if not transcript.segments:
            # Service layer already guards against this (EmptyTranscriptError),
            # but a detector shouldn't assume it's the only caller.
            return CandidateDetectionResult(candidates=[], model="", provider="")

        user_prompt = (
            f"Transcript (language={transcript.language or 'unknown'}, "
            f"duration={transcript.duration_seconds:.2f}s):\n\n"
            f"{_format_transcript(transcript)}"
        )

        try:
            response = self.provider.complete(
                system_prompt=SYSTEM_PROMPT,
                user_prompt=user_prompt,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )
        except LLMError as exc:
            raise LLMDetectionFailedError(f"LLM call failed: {exc.message}") from exc

        raw_candidates = _parse_json_array(response.text)
        candidates = normalize_candidates(raw_candidates, transcript.segments, transcript.duration_seconds)

        logger.info(
            "LLM candidate detection produced %d valid candidate(s) (of %d raw) using %s/%s.",
            len(candidates), len(raw_candidates), response.provider, response.model,
        )

        return CandidateDetectionResult(candidates=candidates, model=response.model, provider=response.provider)
