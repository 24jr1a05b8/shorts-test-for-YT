# Phase 0 — Planning & Architecture
## AI Short-Form Content Automation Platform

---

## 1. Refined Product Specification

**Product name (working):** ClipMiner (placeholder — rename later)

**One-line description:** A tool that ingests a long-form video and outputs a ranked list of short-form clip candidates, each with a timestamp, an explainable score, and the reasoning behind it — then cuts and reformats the top candidates into ready-to-post vertical videos.

**Core hypothesis to validate (see Section 16 of the master doc):**
> Can the system consistently surface better short-form moments than random sampling or fixed-interval slicing?

Everything in Phase 0–4 exists to test this hypothesis as cheaply and quickly as possible. Publishing, analytics, and ML personalization are *downstream* of proving this works.

**Primary user:** a solo creator or small team that has one long-form video (podcast, interview, lecture, stream VOD) and wants candidate shorts without manually scrubbing the timeline.

**Non-goals for v1:**
- No guarantee of virality (explicit product principle).
- No multi-tenant auth/billing.
- No fully automatic hands-off publishing (human approves before anything goes to a platform).
- No bypassing DRM/download restrictions.

**Definition of "done" for a single run:**
1. User submits a video (upload or YouTube URL).
2. System returns N (e.g., 5–10) ranked candidates with timestamps, scores, and reasoning within a bounded time (target: SLA proportional to video length, not to exceed real-time playback duration for v1).
3. User can preview and generate a finished vertical clip for any candidate.

---

## 1.1 Product Direction Updates (recorded as requirements; not yet implemented)

These are forward-looking product direction updates layered onto the Phase
0 spec above. They are recorded here so the long-term shape of the product
is documented, but **none of them are implemented yet** and none required
or triggered a change to the working Phase 1–3 code. Treat Sections 1–9
below as still accurately describing the *current* system; this section
describes where the product is headed.

### 1.1.1 ClipMiner Studio — long-term platform direction

The product is evolving from "AI auto-clipping pipeline" into "AI-native
short-form video creation + editing platform" (ClipMiner Studio),
supporting three eventual input modes — long-form video, written script,
text prompt — converging into a common project/timeline/composition
system, built incrementally. The full target architecture and 13-phase
roadmap were reviewed and approved; current implementation work (Phases
1–3 below) continues unchanged under this umbrella.

### 1.1.2 Kids-first content (core product requirement)

ClipMiner Studio is intended to create and publish short-form content for
children. **Kids-first is now a core product requirement** for all future
content-generation, candidate-selection, editing, captioning,
visual-generation, audio-generation, and publishing workflows.

For candidate detection and future scoring, prioritize:
- age-appropriate subject matter
- clear and simple language
- educational, entertaining, creative, or positive value
- safe and appropriate visuals
- safe and appropriate audio

And explicitly exclude:
- adult-oriented themes
- sexual content
- graphic violence
- dangerous/instructional harmful behavior
- inappropriate profanity or mature language
- deliberately disturbing or frightening material, unless explicitly
  intended and age-appropriate

**Framing constraint:** the system must never be described as guaranteeing
that content is "safe for all children." The eventual implementation will
use explicit age-range targeting plus safety checks scoped to that age
range — not a single unqualified "kid-safe" label.

**Design implication for Phase 4 (not yet designed):** when candidate
scoring/ranking is designed, kids-first suitability must be evaluated as a
**separate dimension from engagement/virality potential** — a candidate
scoring well on engagement but poorly on age-appropriateness should be
visibly flagged as such, not averaged into one blended score.

No safety-filtering system is implemented yet. `LLMCandidateDetector`'s
prompt and the `CandidateMoment` schema are unchanged.

### 1.1.3 Two content-creation modes

Beyond repurposing existing long-form video, the long-term product must
support two major creation modes:

**1. Repurpose Mode** — the secondary path; extends the current Phase 1–3
pipeline:
```
Long-form video / authorized YouTube source
    → transcription
    → candidate detection
    → kids-appropriateness filtering
    → candidate selection
    → short composition
    → captions
    → rendering
    → validation
    → publishing
```

**2. Autonomous Creation Mode — the PRIMARY new product goal.** Not yet
started at any level. **Desired end state:** *give ClipMiner Studio a topic
→ it automatically creates a kids-friendly Short → validates it → renders it
→ and, when auto mode is enabled, publishes it to the configured YouTube
channel.* Fully designed (modules, contracts, interfaces, phases) in
`docs/kids-shorts-workflow.md`:
```
Topic / prompt / content plan
    → kids-appropriate script generation
    → scene breakdown
    → visual asset selection/generation
    → TTS narration
    → background audio
    → captions
    → 9:16 composition
    → rendering
    → quality/safety validation
    → publishing
```

**Publishing as its own domain:** publishing must be architected as a
separate domain/service from generation and rendering, not folded into
either:
```
Generation → Validation → Render → Publish Queue → Platform Publisher
```
The eventual system should support both configurable automatic publishing
and a review-before-publish mode.

**Explicitly out of scope right now:** autonomous video generation,
publishing, TTS, image/video generation, and the web editor. None of these
are implemented. The immediate next technical milestone remains Phase 3
real-world validation, followed by Phase 4 (candidate scoring/ranking) —
not started without explicit approval.

> **See also:** `docs/kids-shorts-workflow.md` — the design and phase plan
> for **both** creation paths: the **Autonomous Kids Content Creation
> Pipeline** (primary goal: topic → script → scenes → visuals → TTS →
> composition → validation → render → metadata → publish; phases A1–A6) and
> Repurpose Mode (Phases 4–10), sharing a common publishing domain
> (`off`/`manual`/`review`/`auto`, with `auto` requiring explicit opt-in).
> **Design only; no implementation yet.**

---

## 2. System Architecture

### 2.1 High-level component diagram

```
┌────────────────────┐
│   Web Dashboard     │  React + Vite + Tailwind
│  (Phase 6, later)   │
└──────────┬──────────┘
           │ REST/HTTP (JSON) + polling or WebSocket for status
┌──────────▼──────────┐
│     API Gateway      │  FastAPI
│  (job orchestration) │
└──────────┬──────────┘
           │ enqueues jobs
┌──────────▼──────────┐
│   Job Queue/Worker   │  starts in-process (simple background tasks),
│                       │  upgrade to Celery/RQ + Redis only if needed
└──────────┬──────────┘
           │
    ┌──────┴───────────────────────────────────────────┐
    │                    Pipeline Stages                 │
    │                                                     │
    │  [1] Ingestion  → [2] Transcription →              │
    │  [3] Candidate Detection → [4] Scoring →            │
    │  [5] Clip Generation → [6] Short-form Editing        │
    └──────┬──────────────────────────────────────────────┘
           │
┌──────────▼──────────┐        ┌───────────────────┐
│   File Storage       │        │   Metadata DB      │
│ (local disk → S3     │        │  SQLite → Postgres │
│  later)               │        │                    │
└──────────────────────┘        └───────────────────┘
```

### 2.2 Component responsibilities

| Component | Responsibility | Boundary |
|---|---|---|
| API Gateway | Accept jobs, expose status, expose results, never does heavy compute inline | HTTP only, no ffmpeg/whisper calls in request thread |
| Ingestion Service | Resolve input (upload path or YouTube URL) → local video file + metadata | Outputs a normalized `SourceVideo` record |
| Transcription Service | Audio → timestamped transcript | Outputs a `Transcript` (list of timed segments) |
| Candidate Detection Service | Transcript → list of `CandidateMoment` | Pure reasoning over text + timestamps, no video access needed |
| Scoring Service | `CandidateMoment` → score + explanation | Deterministic rules + LLM reasoning, no video access needed |
| Clip Generation Service | `(start, end)` + source video → raw `.mp4` clip | ffmpeg only |
| Short-form Editing Service | Raw clip → vertical formatted clip with captions | ffmpeg + (later) face-tracking/cropping |
| Storage | Persist video files, transcripts, clips | Local filesystem abstraction, swappable for S3 |
| Metadata DB | Persist jobs, videos, transcripts, candidates, scores, clip records | SQLite → Postgres |

**Why these boundaries:** each stage consumes the previous stage's structured output and nothing else. This means transcription can be swapped (e.g. Whisper local → a hosted API) without touching candidate detection, and candidate detection/scoring can be iterated on rapidly (this is where the core hypothesis lives) without re-running expensive video/audio work each time.

### 2.3 Data flow (end-to-end)

```
1. User submits YouTube URL or uploads file
        │
2. Ingestion:
   - if YouTube URL → download video (respecting platform ToS / only content
     the user has rights to) → local file
   - if upload → validate file (format, size, duration)
   - extract metadata: duration, resolution, fps, codec
   - extract audio track (ffmpeg) → .wav/.flac
        │
3. Transcription:
   - run speech-to-text on extracted audio
   - produce segments: [{start, end, text, (speaker?)}]
   - store as Transcript linked to SourceVideo
        │
4. Candidate Detection:
   - feed transcript (windowed, with timestamps) to LLM + heuristics
   - LLM identifies semantic boundaries (not fixed-length windows)
   - output: list of CandidateMoment{start, end, transcript_excerpt,
     topic, hook, reason, clip_type, preliminary_score}
        │
5. Scoring:
   - for each candidate, compute dimension scores (hook, curiosity,
     emotion, completeness, information density, payoff, visual
     engagement placeholder, start/end quality)
   - combine into weighted overall score
   - attach human-readable explanation
        │
6. Ranking & Selection:
   - sort by overall score
   - deduplicate/merge overlapping candidates
   - return top N to the user (dashboard or API response)
        │
7. Clip Generation (on-demand, only for user-selected/previewed candidates
   to avoid wasted compute):
   - ffmpeg cut using precise start/end (re-encode for frame accuracy)
   - validate output (duration, playable, has audio)
        │
8. Short-form Editing (on-demand):
   - reformat to 1080x1920
   - burn in captions (from transcript segment already available — no
     re-transcription needed)
   - (later) speaker-aware cropping
        │
9. Preview / Approve → (Phase 7+) Publish → (Phase 8+) Analytics →
   (Phase 9+) Learning loop feeds back into Scoring weights
```

Note the deliberate laziness in steps 7–8: transcription and candidate detection run once for the whole video and are cheap-ish; clip generation and vertical editing run only for clips the user actually wants, since they're the more expensive/slow steps.

---

## 3. Recommended Project Folder Structure

```
clipminer/
├── backend/
│   ├── app/
│   │   ├── api/                  # FastAPI routers
│   │   │   ├── videos.py
│   │   │   ├── jobs.py
│   │   │   └── clips.py
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   └── logging.py
│   │   ├── pipeline/
│   │   │   ├── ingestion/
│   │   │   │   ├── youtube.py
│   │   │   │   ├── upload.py
│   │   │   │   └── metadata.py
│   │   │   ├── transcription/
│   │   │   │   └── whisper_backend.py
│   │   │   ├── candidates/
│   │   │   │   ├── detector.py       # LLM-driven segmentation
│   │   │   │   └── prompts.py
│   │   │   ├── scoring/
│   │   │   │   ├── rules.py          # deterministic dimension scoring
│   │   │   │   ├── weights.py        # documented, versioned weights
│   │   │   │   └── explain.py
│   │   │   ├── clipgen/
│   │   │   │   └── ffmpeg_cut.py
│   │   │   └── shortform/
│   │   │       ├── vertical_format.py
│   │   │       └── captions.py
│   │   ├── models/                # SQLAlchemy models
│   │   │   ├── video.py
│   │   │   ├── transcript.py
│   │   │   ├── candidate.py
│   │   │   └── clip.py
│   │   ├── schemas/                # Pydantic request/response models
│   │   ├── db.py
│   │   └── main.py
│   ├── tests/
│   │   ├── unit/
│   │   ├── integration/
│   │   └── fixtures/               # short sample videos, sample transcripts
│   ├── storage/                    # local dev file storage (gitignored)
│   ├── pyproject.toml / requirements.txt
│   └── Dockerfile (later)
│
├── frontend/                       # Phase 6+
│   ├── src/
│   │   ├── pages/
│   │   ├── components/
│   │   ├── api/
│   │   └── hooks/
│   ├── package.json
│   └── vite.config.ts
│
├── docs/
│   ├── architecture.md             # this document, kept up to date
│   ├── scoring-weights-rationale.md
│   └── phase-log.md                # what shipped in each phase, decisions made
│
├── scripts/
│   └── dev_run_pipeline.py         # CLI to run the pipeline on a local file, no server needed
│
└── README.md
```

**Why a CLI script in `scripts/`:** you should be able to test the entire hypothesis (transcript → candidates → scores) from the command line against a local test video before any web dashboard exists. This directly supports Rule 8 ("don't build UI before the core pipeline works").

---

## 4. Technology Decisions

| Area | Choice | Reasoning |
|---|---|---|
| Backend framework | FastAPI | Async-friendly, good for long-running job orchestration, auto docs, matches team's stated stack |
| Frontend | React + Vite + Tailwind | As specified; fast dev loop, no need to justify further this early |
| Video/audio processing | FFmpeg (via subprocess or `ffmpeg-python`) | Industry standard, scriptable, precise seek/cut control |
| Frame/visual analysis | OpenCV, added only when visual engagement scoring is implemented (Phase 5+) | Avoid pulling in a heavy dependency before it's needed |
| Speech-to-text | Whisper (local, e.g. `faster-whisper`) for MVP | No per-minute API cost during early iteration; timestamps are first-class output. Revisit hosted APIs (e.g. for speed/accuracy trade-offs) once volume grows |
| Candidate detection & scoring reasoning | LLM API (model call abstracted behind an interface, not hardcoded to one vendor/model) | This is the core IP of the product — keep it swappable and prompt-versioned |
| Job execution | In-process background tasks (FastAPI `BackgroundTasks` or a simple asyncio queue) for MVP | Avoid Redis/Celery until concurrent job volume actually requires it (Rule 4) |
| Database | SQLite | Zero-ops for MVP; schema designed to be Postgres-compatible from day one (avoid SQLite-only features) so migration is mechanical, not a rewrite |
| File storage | Local filesystem, abstracted behind a `StorageBackend` interface | Swap to S3/GCS later without touching pipeline code |
| YouTube ingestion | `yt-dlp` or similar, used only for content the user attests they have rights to process | See Section 8 on legal handling |

**Explicitly deferred, per Rule 7 and the phase plan:** custom ML training, Celery/Redis, Postgres, cloud infra (Docker/K8s can come once there's something worth deploying), OAuth/multi-user auth, payments.

---

## 5. Phase-by-Phase Implementation Plan (execution detail)

This expands the master document's phases into concrete engineering milestones and exit criteria — i.e., what "test every major component" (Rule 2) actually means per phase.

**Phase 1 — Ingestion**
- Deliverable: given a local file path or YouTube URL, produce a `SourceVideo` record with duration, resolution, codec, and an extracted audio file.
- Exit criteria: runs successfully on 3 test videos of different formats/lengths; fails loudly and specifically (not a stack trace) on unsupported formats or inaccessible URLs.

**Phase 2 — Transcription**
- Deliverable: `Transcript` with segment-level timestamps for a given `SourceVideo`.
- Exit criteria: timestamps visually verified against the source video for at least 2 test videos (manually scrub to a timestamp, confirm it matches the transcript text).

**Phase 3 — Candidate Detection**
- Deliverable: given a `Transcript`, produce 5–15 `CandidateMoment`s with natural (not arbitrary) boundaries.
- Exit criteria: manual review of candidates on a known test video — do the boundaries make sense to a human? No candidate should start/end mid-sentence.

**Scoring (Section 6 of master doc)**
- Deliverable: each candidate gets dimension scores + overall score + a written explanation.
- Exit criteria: scores are stable (same input → same or near-same output across runs) and explanations are specific to the candidate, not generic boilerplate.

**Phase 4 — Clip Generation**
- Deliverable: given `(video, start, end)`, produce a validated `.mp4`.
- Exit criteria: output duration matches request within tolerance (e.g. ±100ms), audio/video stay in sync, file opens in a standard player.

**Phase 5 — Short-form Editing**
- Deliverable: vertical (1080×1920) version of a clip with burned-in captions.
- Exit criteria: captions are readable, correctly timed, and the crop doesn't cut off the speaker in test footage.

**Phase 6 — Dashboard**
- Deliverable: minimal UI wired to the working pipeline (URL/upload in → status → ranked candidates with reasoning → preview → generate).
- Exit criteria: a non-technical person can run the full flow without help.

**Phase 7 — Publishing / Phase 8 — Analytics / Phase 9 — Learning**
- Left intentionally undetailed here per the master doc — these are only planned once Phases 1–6 are proven out, since detailing them now risks premature architecture decisions.

---

## 6. MVP Definition (concrete)

The MVP is the pipeline in Section 4 above (Phases 1–4, i.e., video → transcript → candidates → scores → cut clips), operable via the CLI script, with no web UI required to prove it works. Vertical formatting (Phase 5) is "MVP+1" — nice to have for a demo, not required to validate the core hypothesis.

**MVP success test:** run the pipeline on 3–5 varied long-form videos (different genres: podcast, tutorial, interview). For each, manually compare the system's top 5 candidates against what a human editor would independently pick. Rough agreement (even partial) is a signal the hypothesis holds; total mismatch is a signal to revisit candidate detection/scoring before building anything else.

---

## 7. Testing Strategy

| Level | What's tested | How |
|---|---|---|
| Unit | Individual pipeline functions (metadata extraction, ffmpeg command construction, score math) | pytest, mocked ffmpeg/LLM calls where appropriate |
| Integration | Full pipeline stage-to-stage (e.g., real audio file → real transcript) | pytest against small fixture videos (a few short, license-clear test clips checked into `tests/fixtures/`) |
| Golden-set regression | Candidate detection + scoring against a fixed, hand-reviewed test video with expected "good" candidates | Re-run whenever prompts/weights change; diff results against the last known-good output |
| Manual/human review | Does a candidate boundary make sense, does a caption look right | Explicit checklist per phase (see exit criteria above), especially before marking a phase "done" |
| End-to-end smoke test | CLI script run against one real video, checked into CI as a fast/short-duration sample | Should complete in CI without needing GPU (small Whisper model or mocked transcription for CI speed) |

**On non-determinism:** LLM-driven candidate detection and scoring won't be bit-for-bit reproducible. Testing strategy here should assert on *properties* (durations reasonable, no mid-sentence cuts, score components present and in range, overall score is a real function of the components) rather than exact output matching.

---

## 8. Major Technical Risks

1. **Transcription accuracy/timestamp drift** — errors compound downstream; a slightly-off timestamp can turn a clean cut into a mid-sentence one. Mitigation: verify timestamps early (Phase 2 exit criteria), consider word-level timestamps if segment-level proves too coarse.
2. **LLM cost and latency at scale** — candidate detection/scoring calls an LLM per video (and potentially per candidate). Mitigation: batch prompts where possible, cache intermediate results, measure cost per video early.
3. **LLM non-determinism undermining "explainability"** — scores/reasoning could vary run to run in ways that erode user trust. Mitigation: prompt design that requires structured, criteria-by-criteria output (per Section 6 of the master doc), not free-form prose.
4. **YouTube ingestion fragility** — download tooling breaks when platforms change; also a legal/ToS consideration (Section 15 of master doc). Mitigation: treat YouTube ingestion as an isolated, swappable module; be prepared for it to need maintenance; keep local upload as the reliable fallback path.
5. **ffmpeg cut precision vs. re-encoding cost** — frame-accurate cuts generally require re-encoding rather than stream copy, which is slower. Mitigation: benchmark both approaches early; decide the trade-off deliberately rather than defaulting.
6. **Scoring weight validity** — nothing yet validates that the chosen weights correlate with real short-form performance (that only comes in Phase 8–9). Mitigation: be explicit with the user/product that early scores are a reasoned heuristic, not a validated predictor, until real performance data closes the loop.
7. **Vertical cropping cutting off the speaker** — naive center-crop of horizontal footage often misses the subject. Mitigation: start with a conservative, documented default crop; treat face/speaker tracking as a clearly scoped later improvement, not an MVP requirement.
8. **Copyright/rights ambiguity** — the system must not be designed around bypassing restrictions. Mitigation: explicit user attestation of rights at ingestion time; no built-in workaround for DRM or platform download restrictions.

---

## 9. Open Questions / Decisions Needed Before Implementation

1. **YouTube ingestion tool** — use `yt-dlp` (or equivalent) — acceptable given Section 15's constraints (user attests to rights), or do you want an explicit rights-confirmation UI step even in the CLI-only MVP?
2. **Whisper deployment** — local (`faster-whisper`, needs a machine with reasonable CPU/GPU) vs. a hosted transcription API (cost-per-minute but zero infra)? This affects dev environment setup immediately.
3. **LLM provider/model for candidate detection & scoring** — any preference or existing account to build against? Affects the abstraction interface design in `pipeline/candidates/` and `pipeline/scoring/`.
4. **Target video length range for MVP testing** — should the pipeline be tuned/tested primarily against short (10–20 min) or long (60+ min) source videos? Affects chunking strategy for transcription and candidate detection (long transcripts may need to be processed in windows for LLM context limits).
5. **Number of candidates/clips per video** — is 5 a hard target, or should it scale with source video length?
6. **"Approximately" fields in Section 5 of the master doc** (topic, hook, reason, clip_type, preliminary_score per candidate) — confirm this exact schema for `CandidateMoment` before implementation, since downstream scoring and the dashboard will both depend on it.
7. **Dev environment** — confirm target OS/runtime for ffmpeg + Whisper (matters for setup instructions and CI).

---

## Next Step

Per Rule 10 and Section 18: no implementation begins until you review and approve (or amend) the above — particularly the Section 9 open questions, since several affect Phase 1 implementation directly. Once confirmed, Phase 1 (Ingestion) starts with the CLI script and a couple of test videos, per the exit criteria in Section 5.
