from __future__ import annotations

import pytest

from app.models.candidate import CandidateDetectionRun, CandidateRunStatus
from app.models.transcript import Transcript, TranscriptSegment, TranscriptStatus
from app.models.video_asset import AssetStatus
from app.pipeline.candidates.detector import (
    CandidateDetectionResult,
    CandidateDetector,
    CandidateMomentResult,
    TranscriptInput,
)
from app.pipeline.candidates.errors import (
    CandidateDetectionError,
    EmptyTranscriptError,
    TranscriptNotCompleteError,
    TranscriptNotFoundError,
)
from app.pipeline.candidates.service import CandidateDetectionService
from app.pipeline.ingestion.service import IngestionService


class _StubDetector(CandidateDetector):
    def __init__(self, result=None, error=None):
        self._result = result
        self._error = error
        self.calls: list[TranscriptInput] = []

    def detect(self, transcript: TranscriptInput) -> CandidateDetectionResult:
        self.calls.append(transcript)
        if self._error:
            raise self._error
        return self._result


def _make_complete_transcript(db_session, storage, valid_video_path, segments=None):
    ingestion = IngestionService(storage=storage, session=db_session)
    asset = ingestion.ingest_upload(temp_file_path=str(valid_video_path), original_filename="v.mp4")
    assert asset.status == AssetStatus.READY

    transcript = Transcript(
        video_asset_id=asset.id, status=TranscriptStatus.COMPLETE, language="en", duration_seconds=20.0
    )
    db_session.add(transcript)
    db_session.flush()

    if segments is None:
        segments = [
            TranscriptSegment(transcript_id=transcript.id, start_time=0.0, end_time=10.0, text="Hello world.", sequence=0),
            TranscriptSegment(transcript_id=transcript.id, start_time=10.0, end_time=20.0, text="Goodbye.", sequence=1),
        ]
    for seg in segments:
        transcript.segments.append(seg)
    db_session.commit()
    return asset, transcript


def _sample_result():
    return CandidateDetectionResult(
        candidates=[
            CandidateMomentResult(
                start_time=0.0, end_time=10.0, title="Great hook",
                transcript_excerpt="Hello world.", reason="Strong opener.", confidence=0.9,
            )
        ],
        model="test-model",
        provider="test-provider",
    )


def test_detect_candidates_no_transcript_raises(db_session, storage, valid_video_path):
    ingestion = IngestionService(storage=storage, session=db_session)
    asset = ingestion.ingest_upload(temp_file_path=str(valid_video_path), original_filename="v.mp4")

    service = CandidateDetectionService(session=db_session, detector=_StubDetector())

    with pytest.raises(TranscriptNotFoundError):
        service.detect_candidates(asset.id)


def test_detect_candidates_transcript_not_complete_raises(db_session, storage, valid_video_path):
    ingestion = IngestionService(storage=storage, session=db_session)
    asset = ingestion.ingest_upload(temp_file_path=str(valid_video_path), original_filename="v.mp4")
    transcript = Transcript(video_asset_id=asset.id, status=TranscriptStatus.PROCESSING)
    db_session.add(transcript)
    db_session.commit()

    service = CandidateDetectionService(session=db_session, detector=_StubDetector())

    with pytest.raises(TranscriptNotCompleteError):
        service.detect_candidates(asset.id)


def test_detect_candidates_empty_transcript_raises(db_session, storage, valid_video_path):
    ingestion = IngestionService(storage=storage, session=db_session)
    asset = ingestion.ingest_upload(temp_file_path=str(valid_video_path), original_filename="v.mp4")
    transcript = Transcript(
        video_asset_id=asset.id, status=TranscriptStatus.COMPLETE, language="en", duration_seconds=5.0
    )
    db_session.add(transcript)
    db_session.commit()

    service = CandidateDetectionService(session=db_session, detector=_StubDetector())

    with pytest.raises(EmptyTranscriptError):
        service.detect_candidates(asset.id)


def test_detect_candidates_success_persists_run_and_candidates(db_session, storage, valid_video_path):
    asset, transcript = _make_complete_transcript(db_session, storage, valid_video_path)
    detector = _StubDetector(result=_sample_result())
    service = CandidateDetectionService(session=db_session, detector=detector)

    run = service.detect_candidates(asset.id)

    assert run.status == CandidateRunStatus.COMPLETE
    assert run.candidate_count == 1
    assert run.llm_provider == "test-provider"
    assert run.llm_model == "test-model"
    assert len(run.candidates) == 1
    assert run.candidates[0].title == "Great hook"
    assert run.candidates[0].sequence == 0

    # The detector received plain, ORM-free transcript data, not the model.
    assert len(detector.calls) == 1
    passed_transcript = detector.calls[0]
    assert isinstance(passed_transcript, TranscriptInput)
    assert passed_transcript.duration_seconds == 20.0
    assert [s.text for s in passed_transcript.segments] == ["Hello world.", "Goodbye."]

    reloaded = db_session.get(CandidateDetectionRun, run.id)
    assert reloaded is not None
    assert reloaded.transcript_id == transcript.id
    assert len(reloaded.candidates) == 1


def test_detect_candidates_failure_marks_run_failed(db_session, storage, valid_video_path):
    asset, _ = _make_complete_transcript(db_session, storage, valid_video_path)
    detector = _StubDetector(error=CandidateDetectionError("llm exploded"))
    service = CandidateDetectionService(session=db_session, detector=detector)

    run = service.detect_candidates(asset.id)

    assert run.status == CandidateRunStatus.FAILED
    assert "llm exploded" in run.error_message
    assert run.candidates == []


def test_redetect_replaces_previous_candidates(db_session, storage, valid_video_path):
    asset, _ = _make_complete_transcript(db_session, storage, valid_video_path)
    detector = _StubDetector(result=_sample_result())
    service = CandidateDetectionService(session=db_session, detector=detector)

    first = service.detect_candidates(asset.id)
    first_id = first.id
    assert len(first.candidates) == 1

    smaller_result = CandidateDetectionResult(
        candidates=[
            CandidateMomentResult(
                start_time=0.0, end_time=5.0, title="Different hook",
                transcript_excerpt="Hello world.", reason="New reason.", confidence=0.5,
            ),
            CandidateMomentResult(
                start_time=10.0, end_time=20.0, title="Second one",
                transcript_excerpt="Goodbye.", reason="Closing line.", confidence=0.4,
            ),
        ],
        model="test-model",
        provider="test-provider",
    )
    detector._result = smaller_result

    second = service.detect_candidates(asset.id)

    assert second.id == first_id
    assert len(second.candidates) == 2
    assert [c.title for c in second.candidates] == ["Different hook", "Second one"]

    all_runs = (
        db_session.query(CandidateDetectionRun)
        .filter(CandidateDetectionRun.video_asset_id == asset.id)
        .all()
    )
    assert len(all_runs) == 1
