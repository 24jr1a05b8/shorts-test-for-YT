"""
Candidate detection orchestration service.

Mirrors TranscriptionService (app/pipeline/transcription/service.py): the
single entry point the API layer and dev CLI call. Loads the persisted
`Transcript`, translates it into the detector's plain `TranscriptInput`
type, calls `CandidateDetector`, and persists
`CandidateDetectionRun` + `CandidateMoment` rows.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.candidate import CandidateDetectionRun, CandidateMoment, CandidateRunStatus
from app.models.transcript import Transcript, TranscriptStatus
from app.pipeline.candidates.detector import CandidateDetector, TranscriptInput, TranscriptSegmentInput
from app.pipeline.candidates.errors import (
    CandidateDetectionError,
    EmptyTranscriptError,
    TranscriptNotCompleteError,
    TranscriptNotFoundError,
)

logger = get_logger(__name__)


class CandidateDetectionService:
    def __init__(self, session: Session, detector: CandidateDetector):
        self.session = session
        self.detector = detector

    def detect_candidates(self, video_id: str) -> CandidateDetectionRun:
        """
        Run candidate detection for `video_id`'s transcript, persisting (and
        returning) its `CandidateDetectionRun`.

        Idempotent-ish: if a run already exists for this video, it is reused
        as the row to update (its candidates are replaced), rather than
        creating a duplicate (`video_asset_id` is unique).

        Raises:
            TranscriptNotFoundError: no Transcript exists for this video yet
                (transcription hasn't been run).
            TranscriptNotCompleteError: the Transcript exists but isn't in
                COMPLETE status (still processing, no audio, or failed).
            EmptyTranscriptError: the Transcript is COMPLETE but has zero
                segments.
            CandidateDetectionError subclasses: the detector itself failed
                (LLM call failed, or its output was unusable). These are
                caught internally and result in a CandidateDetectionRun with
                status=FAILED rather than propagating.
        """
        transcript = (
            self.session.query(Transcript).filter(Transcript.video_asset_id == video_id).one_or_none()
        )
        if transcript is None:
            raise TranscriptNotFoundError(
                f"No transcript for video '{video_id}'. Run transcription first."
            )
        if transcript.status != TranscriptStatus.COMPLETE:
            raise TranscriptNotCompleteError(
                f"Transcript for video {video_id} is not complete "
                f"(status={transcript.status.value})."
            )
        if not transcript.segments:
            raise EmptyTranscriptError(
                f"Transcript for video {video_id} has no segments to analyze."
            )

        run = self._get_or_create_run(video_id, transcript.id)
        run.status = CandidateRunStatus.PROCESSING
        run.error_code = None
        run.error_message = None
        self.session.flush()

        try:
            transcript_input = TranscriptInput(
                segments=[
                    TranscriptSegmentInput(
                        start_time=seg.start_time,
                        end_time=seg.end_time,
                        text=seg.text,
                        sequence=seg.sequence,
                    )
                    for seg in transcript.segments
                ],
                duration_seconds=transcript.duration_seconds or transcript.segments[-1].end_time,
                language=transcript.language,
            )
            result = self.detector.detect(transcript_input)

            run.candidates.clear()
            for i, candidate in enumerate(result.candidates):
                run.candidates.append(
                    CandidateMoment(
                        run_id=run.id,
                        sequence=i,
                        start_time=candidate.start_time,
                        end_time=candidate.end_time,
                        title=candidate.title,
                        transcript_excerpt=candidate.transcript_excerpt,
                        reason=candidate.reason,
                        confidence=candidate.confidence,
                    )
                )
            run.llm_provider = result.provider or None
            run.llm_model = result.model or None
            run.candidate_count = len(result.candidates)
            run.status = CandidateRunStatus.COMPLETE
        except CandidateDetectionError as exc:
            logger.warning("Candidate detection failed for video %s: %s", video_id, exc)
            run.mark_failed(exc.code, exc.message)
        finally:
            self.session.commit()

        return run

    def _get_or_create_run(self, video_id: str, transcript_id: str) -> CandidateDetectionRun:
        existing = (
            self.session.query(CandidateDetectionRun)
            .filter(CandidateDetectionRun.video_asset_id == video_id)
            .one_or_none()
        )
        if existing is not None:
            # Re-running detection (e.g. after a failure, or after the
            # transcript changed) replaces this run's candidates rather than
            # accumulating duplicate runs.
            existing.transcript_id = transcript_id
            existing.candidates.clear()
            return existing

        run = CandidateDetectionRun(
            video_asset_id=video_id, transcript_id=transcript_id, status=CandidateRunStatus.PENDING
        )
        self.session.add(run)
        self.session.flush()
        return run
