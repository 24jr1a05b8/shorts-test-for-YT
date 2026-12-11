# Phase Log

Running record of what shipped in each phase and the notable decisions made
along the way. Kept alongside `architecture.md` so a new contributor (or a
future session) can see not just the current state but *why* it looks this
way.

---

## Phase 0 — Planning & Architecture (complete)

- Produced the initial product spec, system architecture, data flow, folder
  structure, technology decisions, phase plan, MVP definition, testing
  strategy, risks, and open questions.
- Output: `docs/architecture.md` (originally delivered as
  `phase0-architecture.md`).
- Approved with the following defaults locked in: `yt-dlp` for YouTube,
  `faster-whisper` for transcription, a swappable LLM provider interface,
  10–30 min videos for initial testing (no hard cap), ~10 candidates
  generated/5–10 returned, the `CandidateMoment` schema as specified, and a
  Windows/Python/Node/FFmpeg/VS Code dev environment.

## Phase 1 — Video Ingestion (complete)

**Implemented:**
- Project foundation per the Phase 0 folder structure.
- `IngestionSource` abstraction with `LocalUploadSource` and `YouTubeSource`
  implementations.
- FFprobe-based metadata extraction (`pipeline/ingestion/metadata.py`).
- `VideoAsset` SQLAlchemy model + SQLite persistence.
- `LocalStorageBackend` behind a `StorageBackend` interface.
- `IngestionService` orchestrating fetch → store → extract metadata →
  persist, with explicit domain exceptions
  (`pipeline/ingestion/errors.py`) mapped to clean API error responses.
- FastAPI endpoints: `POST /api/videos/upload`, `POST /api/videos/youtube`,
  `GET /api/videos/{id}`, `GET /health`.
- CLI script (`scripts/dev_run_pipeline.py`) to run ingestion without the
  API server.
- 33 tests (unit + integration) using real ffmpeg-generated fixtures.

**Decisions made during implementation (not pre-specified, chosen and
flagged per Rule 10):**
- `database_url` defaults to a SQLite file *inside* `storage_root` rather
  than a fixed path, so overriding `CLIPMINER_STORAGE_ROOT` alone is
  sufficient (e.g. for tests or alternate environments) without also having
  to override `CLIPMINER_DATABASE_URL`.
- Clip generation for a candidate is deferred until the user actually
  requests a preview/export (documented in `architecture.md`, reaffirmed
  here) — not a Phase 1 concern yet, but the storage/DB shapes were kept
  compatible with it.
- Upload ingestion does not duplicate the temp file the API layer already
  wrote to disk; `LocalUploadSource.fetch` treats the temp path as the
  source of truth and only the `IngestionService` copies it into permanent
  storage. This avoids a redundant copy for large files.
- `Settings` was changed from a frozen to a mutable dataclass so tests can
  safely monkeypatch individual values (e.g. `max_upload_size_bytes`)
  without needing to reconstruct the whole settings object.

**Known limitations (see Phase 1 completion report for full list):**
- No background job queue — ingestion is synchronous within the request.
  Fine for Phase 1 (metadata extraction is fast); revisit once
  transcription (Phase 2, slower) is wired into the same request/response
  cycle.
- YouTube downloading is implemented but not exercised against the real
  network in this environment (sandboxed; no YouTube egress available at
  build time) — validated via unit tests with a mocked `yt-dlp` instead.
  Recommend a real-network smoke test in your own environment before
  relying on it.

## Phase 2 — Transcription (implementation complete; two exit criteria pending on your own network)

**Implemented:**
- `TranscriptionBackend` abstraction (`pipeline/transcription/backend.py`)
  with `FasterWhisperBackend` as the concrete implementation — the only
  module allowed to import `faster_whisper`.
- `audio.py`: ffmpeg-based extraction to 16kHz mono WAV, stored via the
  existing `StorageBackend`, reused (not re-extracted) on repeat calls.
- `Transcript` / `TranscriptSegment` SQLAlchemy models, with
  `speaker_label`/`words_json` reserved (nullable, unused) for future
  phases.
- `TranscriptionService` orchestrating validate → extract/reuse audio →
  transcribe → normalize → persist, with domain exceptions
  (`pipeline/transcription/errors.py`) and a `NO_AUDIO` status distinct
  from a real failure.
- FastAPI endpoints: `POST /api/videos/{id}/transcribe`,
  `GET /api/videos/{id}/transcript`.
- CLI script (`scripts/dev_transcribe.py`) to run transcription without the
  API server.
- 34 new tests (unit + integration), 67 total passing.

**Bug found and fixed during implementation:** a video with no audio stream
at all made `ffmpeg -vn` exit non-zero (nothing to write), which was
indistinguishable from a genuine extraction failure. Fixed by probing for
an audio stream via `ffprobe` before attempting extraction (same check
Phase 1's `metadata.py` already does), so `NO_AUDIO` is now detected
correctly instead of being misreported as `AudioExtractionError`.

**Decisions made during implementation:**
- `whisper_compute_type` defaults to `"default"` rather than a hard-coded
  value like `int8`, so ctranslate2 picks whatever's actually supported on
  the running machine.
- Re-transcribing a video reuses its existing `Transcript` row (unique on
  `video_asset_id`) and replaces its segments, rather than accumulating
  duplicate transcripts.
- `whisper_model_download_root` lives inside `storage_root` by default,
  matching the `database_url` pattern from Phase 1 — one
  `CLIPMINER_STORAGE_ROOT` override relocates everything.

**Known limitations:**
- Synchronous transcription endpoint (no job queue yet, per the locked
  decision) — will block for the duration of transcription; documented in
  `api/transcripts.py` as the point to add a background-job endpoint if
  this becomes impractical.
- **This build environment cannot reach `huggingface.co`** (network
  egress is domain-allowlisted and does not include it), so the real
  `small` Whisper model cannot be downloaded here. Real transcription,
  performance measurement, and manual timestamp verification — all three
  hard Phase 2 exit criteria — could not be completed in this sandbox and
  must be run in your own environment (commands and instructions in the
  completion report delivered alongside this log entry). Everything that
  *could* be verified here (real ffmpeg audio extraction, DB persistence,
  API wiring, CLI, and the whisper backend's own logic against a mocked
  model) was verified.

## Phase 3 — Candidate Detection (implementation complete; real LLM verification pending your own API key)

**Implemented:**
- `LLMProvider` abstraction (`pipeline/llm/provider.py`) with
  `AnthropicLLMProvider` (`pipeline/llm/anthropic_provider.py`) as the first
  concrete implementation — talks to the Anthropic Messages API directly
  over HTTPS via `httpx` (already a project dependency), not a new SDK.
- `CandidateDetector` abstraction (`pipeline/candidates/detector.py`) with
  `LLMCandidateDetector` as the first concrete implementation. Takes plain
  `TranscriptInput`/`TranscriptSegmentInput` dataclasses, never the
  SQLAlchemy `Transcript` model, ffmpeg, FasterWhisper, file paths, or HTTP
  objects.
- `CandidateDetectionRun` / `CandidateMoment` SQLAlchemy models, same
  parent-run + ordered-children shape as `Transcript`/`TranscriptSegment`.
- `normalize_candidates()`: validates every candidate's timestamps against
  transcript duration, and — rather than trusting the LLM's own claimed
  `transcript_excerpt` — *derives* the excerpt from the real transcript
  segments overlapping that time window. A candidate whose window has zero
  real transcript coverage (hallucinated/out-of-range timestamp) is
  dropped, not persisted with fabricated content.
- `CandidateDetectionService` orchestrating validate transcript state →
  detect → normalize → persist, with domain exceptions
  (`pipeline/candidates/errors.py`), mirroring `TranscriptionService`.
- FastAPI endpoints: `POST /api/videos/{id}/candidates`,
  `GET /api/videos/{id}/candidates`.
- CLI script (`scripts/dev_detect_candidates.py`).
- Config: `CLIPMINER_LLM_PROVIDER` (default `none`, only `anthropic`
  implemented), `CLIPMINER_LLM_API_KEY`, `CLIPMINER_LLM_MODEL` (default
  `claude-sonnet-5`), `CLIPMINER_LLM_TEMPERATURE` (default `0.0`),
  `CLIPMINER_LLM_MAX_TOKENS`.
- 48 new tests (unit + integration), 115 total passing.

**Bug found and fixed during implementation:** the candidates API endpoint
originally resolved `get_llm_provider()` via a plain function call inside a
try/except, to catch its `LLMConfigurationError` cleanly. That broke
`app.dependency_overrides` (FastAPI only intercepts `Depends()`-injected
callables), which the test suite relies on. Fixed by keeping
`get_llm_provider` as a real `Depends()` (restoring override-ability) and
adding an app-level `@app.exception_handler(LLMError)` in `main.py`
instead — Starlette dispatches exceptions raised during dependency
resolution through the same handler registry as endpoint-body exceptions,
so this still returns a clean 503 with the right error code rather than a
raw traceback.

**Decisions made during implementation:**
- `transcript_excerpt` is derived deterministically from real transcript
  segments rather than trusted from the LLM's own output — this is what
  makes "candidate text must correspond to the transcript window" a
  structural guarantee rather than a hope.
- Per-candidate validation failures (bad timestamps, blank fields, no
  transcript overlap) are dropped with a logged warning, not raised — same
  filtering approach `normalize_segments` uses in Phase 2. A structurally
  unusable LLM response (not JSON, not an array) is a hard
  `InvalidCandidateOutputError` instead.
- `llm_temperature` defaults to `0.0` for the most deterministic candidate
  detection configuration achievable with an LLM, per your requirement.
- Re-running detection on a video reuses its existing
  `CandidateDetectionRun` row (unique on `video_asset_id`) and replaces its
  candidates, matching the Phase 2 re-transcribe pattern.

**Known limitations:**
- Synchronous endpoint (no job queue), same decision as Phase 2.
- No real Anthropic API key is available in this environment
  (`CLIPMINER_LLM_API_KEY` unset), so genuine end-to-end LLM candidate
  detection could not be run here. Unlike Phase 2's Whisper model
  (blocked by network egress to `huggingface.co`), `api.anthropic.com` IS
  reachable from this sandbox — confirmed by a real request with a bogus
  key, which correctly reached the API and returned a clean
  `LLMRequestError` wrapping the real 401. Once you provide a real API
  key, this environment can actually run genuine candidate detection (a
  meaningfully better position than Phase 2's Whisper verification, which
  required your own machine).

## Phase 3 real-world validation attempt (2026-09-27) — blocked, no code changes

Audited the Phase 3 implementation against the prior completion report: all
named files present and unchanged, 115/115 tests still passing. Attempted
real-world validation (real video → real transcription → real Anthropic
API → manual candidate review) per your request, but two hard blockers
exist in this sandbox and neither was worked around:

1. **No `CLIPMINER_LLM_API_KEY` configured** anywhere in this environment.
2. **No real 10–30 minute video with speech available.** Searched the
   whole filesystem; the only file over a few seconds is a silent 61s
   LaTeX sample animation (`texlive/.../example-movie.mp4`, video-only, no
   audio stream) — not suitable. Only Phase 1/2's ~3s synthetic test
   fixtures otherwise exist.

What I verified for real instead (not mocked): ffmpeg/ffprobe/Python/deps
all present and working; a real CLI run with no key configured fails
cleanly (`llm_configuration_error`, no traceback); a real HTTP round trip
to `api.anthropic.com` with an invalid key reaches the API and returns a
clean `LLMRequestError` wrapping the genuine 401 (confirms the network
path and error wrapping both work end to end — the only thing untested is
a *valid* key). No code changed; no bug found.

Real-world validation (Sections 3–8 of the request) is **PENDING** on
your side: a real API key and a real long-form test video.

## Product direction updates recorded (2026-10-04) — documentation only

Two product direction updates recorded in `docs/architecture.md` Section
1.1, at your request:

1. **Kids-first content** is now a core product requirement for all future
   content-generation, candidate-selection, editing, captioning,
   visual-generation, audio-generation, and publishing work. Phase 4
   (candidate scoring/ranking, not yet designed) must treat kids-first
   suitability as a separate dimension from engagement potential, not
   blended into one score. The system must never claim to guarantee
   content is "safe for all children" — the eventual design uses explicit
   age-range targeting plus scoped safety checks instead.
2. **Two content-creation modes** for the long-term platform: Repurpose
   Mode (extends the current pipeline) and Autonomous Creation Mode (new:
   topic/prompt → script → scene breakdown → visuals → TTS → composition →
   render → validation → publishing). Publishing is to be architected as
   its own domain, separate from generation and rendering, supporting both
   automatic and review-before-publish operation.

No code was changed for either update. Phase 1–3 implementation,
`LLMCandidateDetector`'s prompt, and the `CandidateMoment` schema are all
unmodified. Phase 3 real-world validation is still the immediate next
milestone (pending a real API key and a real test video from you); Phase 4
remains unstarted pending your approval.

## Kids Shorts workflow designed (2026-10-04) — documentation only

Recorded the design + phase plan for the kids-first Shorts
generation → publishing workflow requested by the operator, as
`docs/kids-shorts-workflow.md` (companion to `architecture.md` Section
1.1). **No code was written; no existing module was changed.**

What the document specifies:

- The end-to-end stage map from the existing Phases 1–3 into a proposed
  Phases 4–10: clip generation, vertical/caption editing, a mandatory
  kids-safety gate + validation, metadata/thumbnail, a publish queue, a
  YouTube publisher, and a scheduler.
- Data-model contracts (`Clip`, `ClipCaption`, `PublishChannel`,
  `PublishJob`), API contracts (clip + publish routers), the
  configuration contract (added to `backend/.env.example` as an inert,
  commented, reserved block), and CLI contracts (`dev_*.py` scripts) —
  all following the conventions established in Phases 1–3.
- Platform constraints verified against current Google documentation
  (upload quota bucket, mandatory "made for kids" / COPPA declaration,
  AI-content disclosure rules, inauthentic-content policy, new-channel
  limits) and the design decisions they force.
- Four publishing modes (`off` / `manual` / `review` / `auto`) with
  approval required by default, and a `private` default privacy status.
- Seven open questions that block specific phases (age range, caption
  style, cut precision, thumbnails, target project/channel, AI-disclosure
  API support, scheduling cadence).

Deliberately **not** done: the Autonomous Creation Mode's script/scene/
TTS/visual stages are reserved at the interface level only. Per the
project's "no implementation without approval" rule, Phase 4 does not
start until the blocking open questions are answered and the plan is
approved. Recommended first step remains generate-only Phase 4 (no
compliance/quota risk).

## Kids Shorts design revised — two creation paths (2026-10-04) — documentation only

Revised `docs/kids-shorts-workflow.md` at the operator's direction to make
the two content-creation paths explicit and to elevate **Autonomous
Creation Mode** to the primary new product goal. **No code written; no
Phase 1–3 module touched** (still 73 `.py` files; `app/pipeline/` unchanged).

Changes:

- Reframed the title/intro and Section 1 around two paths with an explicit
  priority order: (1) Autonomous Creation Mode (primary), (2) Repurpose Mode
  (secondary), plus the desired end state in one sentence.
- Restructured Section 3 into two stage maps (Autonomous `A1–A6`, Repurpose
  `1–6`) converging on a shared spine (validation → render → metadata →
  publish queue → publisher → scheduler), plus a combined stage→module map
  tagged by path.
- Rewrote Section 4 to describe both modes in detail and to state why a
  single shared downstream spine exists.
- Added the Autonomous contracts: data models (Section 5.5 —
  `CreationProject`, `ScriptSection`, `Scene`, `VisualAsset`,
  `NarrationAsset`, `Composition`, plus a `Clip` convergence revision),
  API (Section 6.4 — `/api/creation/projects…`), config (Section 7.1), and
  CLI (`dev_autocreate.py`, `dev_creation_step.py`).
- Added the Autonomous phase plan (Section 9.2 — `A1–A6`) with per-phase
  modules and exit criteria, and five new open questions (Section 12).
- Preserved the publishing architecture unchanged: `off` / `manual` /
  `review` / `auto`, with `auto` still requiring explicit opt-in
  (`CLIPMINER_PUBLISH_REQUIRE_APPROVAL=true` default; `private` default).
- Updated `docs/architecture.md` Section 1.1.3 to mark Autonomous Creation
  Mode as the primary goal (with the desired end state) and Repurpose Mode
  as the secondary path.

Still design-only. No implementation begins until this revised design is
approved and the Section 12 questions are answered.

## A1 — Autonomous Creation project foundation (2026-10-04) — implemented & tested

First implementation milestone of the Autonomous Creation Mode (the primary
product path; docs/kids-shorts-workflow.md §4.1 / §9.2). Implements the A1
foundation only: a persistent `CreationProject` created from a topic, plus
the domain model, service, API, config, CLI, and tests that later A2–A6
stages will build on.

**Implemented:**
- `models/creation.py` — `CreationProject` (`creation_projects`) with the
  fields from the design contract: id, topic, age_target, mode, status,
  llm_provider/llm_model (nullable, unused in A1), error_code/error_message,
  created_at/updated_at; plus the `AgeTarget`, `CreationMode`,
  `CreationStatus` enums (see decisions below).
- `pipeline/planning/` (new package) — `service.py` (`CreationProjectService`:
  create / get / list) and `errors.py` (`CreationError`, `InvalidTopicError`,
  `UnknownAgeTargetError`, `ProjectNotFoundError`), following the
  Service + domain-errors pattern of Phases 1–3.
- `schemas/creation.py` — `CreationProjectCreateRequest` /
  `CreationProjectResponse` (Pydantic, `from_attributes`).
- `api/creation.py` — `POST /api/creation/projects`,
  `GET /api/creation/projects`, `GET /api/creation/projects/{id}`. The router
  holds no business logic; domain errors map to 422/404 with the standard
  `{error_code, message}` body.
- Config: `CLIPMINER_AGE_TARGET` (default `preschool`) read as
  `settings.default_age_target` — the only new config A1 needs. The other
  creation config from the design (§7.1) is left inert/unused.
- `db.py` — `init_db()` registers the new model; `main.py` — router wired in
  (app version → 0.4.0).
- CLI: `scripts/dev_autocreate.py` — create a project from a topic (`--age`
  optional). Runs no downstream stage.
- 17 new tests (9 unit, 8 integration), all passing.

**What A1 explicitly does NOT do (later milestones):** no content planning,
script, scene, visual, TTS, caption, composition, validation, render,
publishing, or scheduling — and no LLM/ffmpeg/TTS call of any kind. A newly
created project is always `status=draft`.

**Decisions made during implementation:**
- `age_target` is stored as a plain `String(32)` (matching the design
  contract) and validated against an `AgeTarget` enum in the service, so the
  still-open age-bucket question (§12) is answered by adding an enum member —
  no schema or pipeline change. Initial buckets: `preschool`,
  `early_elementary`, `late_elementary`; default from `CLIPMINER_AGE_TARGET`.
- `CreationStatus` defines the full designed state machine, but A1 only ever
  sets `draft`; the downstream members are never set by A1 code.
- Request-level validation of the raw `topic` is Pydantic's job
  (`max_length`); the *domain* rule (non-blank after trim) lives in the
  service, so the API and the CLI share the same `invalid_topic` behavior.
  Unknown age buckets raise `unknown_age_target` (422) rather than silently
  defaulting.
- No `CLIPMINER_CREATION_ENABLED` master switch was added: A1 makes no
  external call and has no external effect, so a gate would be speculative.
  It is deferred to the first phase that spends money or quota.

**Validation:**
- Full suite: 96 passed / 36 failed. Baseline before A1 was 79 passed / 36
  failed — the *same* 36 failures, all pre-existing and environmental: this
  sandbox has no ffmpeg/ffprobe on PATH (those tests need real
  ffmpeg-generated fixtures) so they fail with `ffmpeg_not_available`. A1
  added 17 passing tests and no new failures. (The Phase 3 log records 115
  passing where ffmpeg is present.)
- A1 tests in isolation: 17 passed.
- CLI: `dev_autocreate.py "Why do rainbows have seven colors?" --age
  preschool` → exit 0 with the project JSON (`status: draft`); the default-age
  path → exit 0; `--age toddler` → exit 1 with `[unknown_age_target]`.
- No A2–A6 modules exist (`pipeline/script|scenes|visuals|tts|compose|render|
  publish|validation` absent); `pipeline/planning/` holds only `__init__.py`,
  `errors.py`, `service.py`.

No claim of real AI generation or video creation: A1 only persists a project
record.

## A2 — Content planning & script generation (2026-10-04) — implemented & tested

Second implementation milestone of the Autonomous Creation Mode (primary
product path). Turns a `CreationProject` topic into a validated content plan
and an ordered, kids-appropriate script, using the **existing `LLMProvider`
abstraction**. A2 only — no scenes, visuals, TTS, captions, composition,
validation, render, or publishing.

**Implemented:**
- `models/creation.py` — added `ContentPlan` (`content_plans`: title,
  learning_objective, hook; one per project) and `ScriptSection`
  (`script_sections`: sequence, heading, narration, estimated_seconds), plus
  the `CreationProject.plan` (one-to-one) and `.sections` (ordered,
  cascade delete-orphan) relationships. `ScriptSection` is deliberately
  independent of the future Scene/VisualAsset/NarrationAsset models (A3+).
- `pipeline/planning/planner.py` — `ContentPlanner` ABC + `LLMContentPlanner`,
  with the age prompt (`SYSTEM_PROMPT`), code-owned `AGE_TARGET_GUIDANCE`,
  the shared `parse_json_object` helper, and deterministic
  `normalize_content_plan` validation.
- `pipeline/script/` (new package) — `writer.py` (`ScriptWriter` ABC +
  `LLMScriptWriter`, `normalize_sections`) and `errors.py`
  (`ProjectNotPlannedError`, `ScriptGenerationFailedError`,
  `InvalidScriptOutputError`, all subclassing the creation-domain
  `CreationError`).
- `pipeline/planning/errors.py` — added `InvalidProjectStateError`,
  `PlanGenerationFailedError`, `InvalidPlanOutputError`.
- `pipeline/planning/service.py` — added `generate_plan()` and
  `generate_script()` plus `_require_status()` / `_get_plan()`; the A1
  create/get/list surface is unchanged.
- `schemas/creation.py` — `ContentPlanResponse`, `ScriptSectionResponse`, and
  `CreationProjectDetailResponse` (project + plan + sections).
- `api/creation.py` — `POST /api/creation/projects/{id}/plan` and
  `.../script`, both using `Depends(get_llm_provider)` (the candidate-API
  pattern) and returning the project detail.
- CLI: `scripts/dev_creation_step.py <project_id> {plan,script}`. Later
  stages are not accepted (`choices=("plan","script")`).
- 39 new tests (9 planner, 11 writer, 10 service, 9 API), all passing.

**Structured LLM contracts (deterministically validated before persistence):**
- Plan: `{"title", "learning_objective", "hook"}` — all required and
  non-blank, else `invalid_plan_output`.
- Script: `{"sections": [{"heading", "narration", "estimated_seconds"?}]}` —
  malformed individual sections are dropped (logged); zero usable sections
  is a hard failure. `estimated_seconds` is normalized to `None` if absent
  or invalid.

**Truthful status (never falsely "complete"):**
- New project → `draft`; after `/plan` → `planning`; after `/script` →
  `scripting` (explicitly NOT `ready`). Generation failures mark the project
  `failed` with `error_code`/`error_message` and persist nothing.
- Re-planning replaces the plan and clears any existing script (a new plan
  invalidates the script derived from it).

**Kids-first (explicitly, but NOT a safety certificate):** both prompts are
scoped to the project's `age_target` via code-owned guidance text, and both
prompts state that the goal is a writing target validated downstream. **A2
performs no content-safety validation** — that is the later shared Kids
Safety Validation stage's responsibility.

**Configuration:** none added. A2 reuses the existing
`CLIPMINER_LLM_PROVIDER` / `_API_KEY` / `_MODEL` / `_TEMPERATURE` /
`_MAX_TOKENS` settings. No speculative visual/TTS/publishing config.

**Decisions made during implementation:**
- Added a `ContentPlan` table. The workflow doc's §5.5 names `ScriptSection`
  but has no plan-level table, while A2 must persist the plan's
  title/objective/hook; `ScriptSection` holds only per-beat heading/narration,
  so the plan record was needed.
- New domain errors subclass the single creation-domain base `CreationError`,
  so the API keeps one `except` path across A1/A2.
- Stage endpoints return `CreationProjectDetailResponse` so status, plan, and
  sections are observable from one response; the A1 endpoints/responses are
  untouched.

**Bug found and fixed during implementation:** the first A2 run failed 4 tests
with `NameError: name 'CreationError' is not defined` — `generate_plan`/
`generate_script` caught `CreationError` but the import was missing from
`pipeline/planning/service.py`. Fixed by importing it; A2 then went 39/39.

**Validation:**
- A2 tests in isolation: 39 passed (9 planner + 11 writer + 10 service +
  9 API).
- Full suite: 135 passed / 36 failed. Before A2 it was 96 passed / 36 failed
  — the same 36 pre-existing environmental failures (no ffmpeg/ffprobe on
  PATH; those tests need real ffmpeg-generated fixtures and fail with
  `ffmpeg_not_available`). A2 added 39 passing tests and **no new failures**
  (verified the failing set is byte-for-byte the same 10 Phase 1-3 files).
- No A2 test makes a real paid LLM call — every test injects a fake
  `LLMProvider` / `ContentPlanner` / `ScriptWriter`.
- CLI: `scenes` stage refused (exit 2); no provider configured → exit 1
  `llm_configuration_error`; configured provider + missing project → exit 1
  `project_not_found` (no LLM call).
- No A3+ packages exist (`pipeline/scenes|visuals|tts|compose|render|
  publish|validation` absent); only `script` was added.
- Phase 1-3 code unchanged (only creation/script modules were touched).

No claim of real AI generation or video creation, and no claim that the
generated content is fully safety-certified.

## A3 — Scene breakdown / storyboard (2026-10-04) — implemented & tested

Third implementation milestone of the Autonomous Creation Mode (primary
product path). Transforms the approved script into an ordered
visual/storyboard representation using the **existing `LLMProvider`**
abstraction. A3 only — no visual assets, TTS/narration, composition,
validation, render, or publishing.

**Implemented:**
- `models/creation.py` — added `SceneStatus` (`pending` | `assets_ready` |
  `failed`) and `Scene` (`scenes`: sequence, script_section_id, narration_text,
  visual_brief, start_time/end_time, status) plus `CreationProject.scenes`
  (ordered, cascade delete-orphan). `Scene` is independent of `VisualAsset` /
  `NarrationAsset` / `Composition` (A4+); its timing stays `null` because it is
  resolved during composition (A6).
- `pipeline/scenes/` (new package) — `parser.py` (`SceneParser` ABC +
  `LLMSceneParser`, deterministic `normalize_scenes`) and `errors.py`
  (`ProjectNotScriptedError`, `SceneGenerationFailedError`,
  `InvalidSceneOutputError`, all subclassing the creation-domain
  `CreationError`).
- `pipeline/planning/service.py` — added `generate_scenes()` and
  `_get_sections()` plus `SCENES_ALLOWED_STATUSES`; A1/A2 methods unchanged.
- `api/creation.py` — `POST /api/creation/projects/{id}/scenes` (uses
  `Depends(get_llm_provider)`, returns `CreationProjectDetailResponse`).
- `schemas/creation.py` — `SceneResponse`; `scenes` on the detail response.
- Config: `CLIPMINER_SCENE_MAX_COUNT` (12) and
  `CLIPMINER_SCENE_MAX_DURATION_SECONDS` (120) — the workflow doc leaves these
  open (§12), so they are configuration, not architecture.
- CLI: `scripts/dev_creation_step.py` now accepts `scenes`.
- 34 new tests (16 parser, 12 service, 6 API), all passing.

**Structured LLM contract (validated before persistence):**
`{"scenes": [{"narration_text", "visual_brief", "script_section_sequence"?}]}`
— `narration_text` and `visual_brief` are required and non-blank; malformed
items are dropped; a `script_section_sequence` that does not reference a real
script section is a hallucination signal and the scene is dropped; zero usable
scenes is a hard failure.

**Truthful status:** `scripting` → `scenes` on success (never `ready`, never
an A4/A5/A6 state); failures mark the project `failed` and persist nothing.
Re-running replaces existing scenes.

**Limits (config-driven, deterministic):** scenes beyond
`CLIPMINER_SCENE_MAX_COUNT` are truncated keeping the first N (with a warning);
`CLIPMINER_SCENE_MAX_DURATION_SECONDS` is advisory only (logged) because
timing is not final until A6.

**Kids-first (explicit, but NOT a safety certificate):** the scene prompt is
scoped to the project's `age_target` via the shared code-owned guidance.
**A3 performs no visual or content-safety validation** — that is the later
shared Kids Safety Validation stage's responsibility. Scenes are a storyboard,
not verified visuals.

**Bug found and fixed during implementation:** the CLI's `scenes` stage was not
wired and fell through to `else:`, which would have silently run
`generate_script` instead. Fixed by adding an explicit `elif stage == "script"`
and a `scenes` branch. A related argparse bug was also fixed: a list passed to
`parse_args()` is the *args only* (it does not strip a program name, defaulting
to `sys.argv[1:]`), so the argument-order helper now returns args without
`argv[0]`. Both argument orders (`<project_id> scenes` and `scenes
<project_id>`) now work and dispatch to the correct service method.

**Test bug found and fixed:** `test_scenes_llm_not_configured_returns_503`
installed the failing-provider override before scripting the project, but
`/plan` and `/script` also require a provider — reordered so the project is
scripted with the working fake first. (The implementation was correct; no
A3 defect was found by the tests.)

**Validation:**
- A3 tests in isolation: **34 passed** (16 parser + 12 service + 6 API).
- A1 + A2 regression: **56 passed**.
- Full suite: **169 passed / 36 failed**. Before the A3 tests it was 135 passed
  / 36 failed — the same 36 pre-existing environmental failures, all
  `FfmpegNotAvailableError` ("ffmpeg/ffprobe were not found on this machine")
  because this sandbox has no ffmpeg on PATH and those Phase 1-3 tests need
  real ffmpeg-generated fixtures. **Zero failures in any creation/scene test.**
- No A3 test makes a real paid LLM/API call — every test injects a fake
  `LLMProvider` / `ContentPlanner` / `ScriptWriter` / `SceneParser`.
- A4-A6 boundary holds: no `VisualAsset`, `NarrationAsset`, or `Composition`
  model, table, or code exists; no images/audio/video are generated and
  ffmpeg is not invoked by A3.

## A4 — Visual assets (2026-10-04) — implemented & tested

Fourth milestone of the Autonomous Creation Mode (primary path). Consumes the
persisted `Scene[]` from A3 and produces one `VisualAsset` per scene using a
provider-neutral abstraction. A4 only — no TTS/narration (A5), no composition
(A6), no rendering, publishing, scheduling, or the shared safety gate.

**Implemented:**
- `models/creation.py` — `VisualAssetType` (`generated_image` /
  `generated_video` / `selected_asset`), `VisualAssetStatus` (`pending` /
  `ready` / `failed`), and `VisualAsset` (`visual_assets`). `scene_id` is
  nullable and **not** unique (a scene may end up with several assets), with
  collection relationships on both `Scene` and `CreationProject`.
- `pipeline/visuals/` (new package) — `provider.py` (`VisualAssetProvider`
  ABC + `VisualAssetRequest` / `VisualAssetResult`), `spec.py`
  (`build_visual_spec`, `KIDS_VISUAL_GUIDANCE`, `DEFAULT_ASPECT_RATIO`),
  `errors.py` (`VisualAssetError`, `ProjectNotScenesError`,
  `VisualProviderConfigurationError`, `VisualGenerationFailedError`,
  `InvalidVisualAssetResultError`).
- `pipeline/planning/service.py` — `generate_visual_assets()` + `_get_scenes()`
  + `ASSETS_ALLOWED_STATUSES`; A1-A3 methods unchanged.
- `api/creation.py` — `POST /projects/{id}/assets` and
  `GET /projects/{id}/assets`; `schemas/creation.py` — `VisualAssetResponse`
  and `visual_assets` on the detail response; `main.py` — app-level handler
  mapping `VisualProviderConfigurationError` to a clean 503 (mirrors the
  `LLMError` handler).
- `api/deps.py` — `get_visual_asset_provider()` DI factory (raises a clean
  configuration error by default; a vendor is added as a branch here only).
- Config: `CLIPMINER_VISUAL_PROVIDER` (`none`), `CLIPMINER_VISUAL_ASPECT_RATIO`
  (`9:16`), `CLIPMINER_VISUAL_WIDTH` (1080), `CLIPMINER_VISUAL_HEIGHT` (1920).
- CLI: `dev_creation_step.py` gains `assets` (both argument orders).
- 39 new tests (6 provider, 9 spec, 14 service, 10 API), all passing.

**Concept separation (§15):** `Scene` = what happens; `build_visual_spec()` =
what visual should be produced (deterministic, built in code — not dumped
from the scene object, not LLM-generated); `VisualAsset` = what was actually
produced (or that nothing was yet). Composition (A6) remains separate.

**Deterministic visual specification:** includes the project's age target and
plan (topic, title, learning objective, hook), the scene's narration and
visual brief, the required aspect ratio, and code-owned
`KIDS_VISUAL_GUIDANCE` for the age bucket. Same inputs always produce the
same specification. **This is guidance, not a safety guarantee** — A4 performs
no safety classification or certification; that is the later shared Kids
Safety Validation stage's job.

**Truthful status:** `scenes` → `assets` on success (never `ready`, never an
A5/A6 state). Failure semantics match A2/A3: assets are built in memory and
persisted only if **every** scene succeeds, so a partial failure marks the
project `failed` and persists nothing — partial success is never reported as
success.

**No provider decision was made.** No vendor is implemented; `VisualAsset` and
the request/result types carry only provider-neutral fields, and adding a
vendor is a single branch in `get_visual_asset_provider` with no change to
the service or domain. The app boots and runs A1-A3 with no visual provider
configured; A4 then reports `visual_provider_not_configured`.

**Validation:**
- A4 tests in isolation: **39 passed**.
- A1+A2+A3 regression: **90 passed**.
- Full suite: **208 passed / 36 failed**. Before A4 it was 169 passed / 36
  failed — the same 36 pre-existing environmental failures
  (`FfmpegNotAvailableError`, no ffmpeg/ffprobe on PATH). **Zero failures in
  any creation/scene/visual test.**
- No test makes a real paid visual API call; every provider is an injected
  fake, and the CLI/API were exercised with no provider configured (clean
  configuration error).
- A5/A6 boundary verified: no `pipeline/tts|compose|render|publish|validation`
  packages, no `NarrationAsset`/`Composition` models or tables, and creation
  tables are exactly `content_plans`, `creation_projects`, `scenes`,
  `script_sections`, `visual_assets`.

No claim that any generated visual is appropriate or "safe for all children";
the shared safety-validation stage remains outstanding.

## A5 — TTS / narration (2026-10-04) — implemented & tested

Fifth milestone of the Autonomous Creation Mode (primary path). Consumes the
existing `ScriptSection[]` and produces `NarrationAsset[]` through a
provider-neutral abstraction. A5 only — no composition, subtitles, FFmpeg
rendering, music/SFX, publishing, scheduling, or shared safety validation.

**State-machine decision (the one architecture change):** A4 (`assets`, from
`Scene[]`) and A5 (`narration`, from `ScriptSection[]`) are **parallel asset
tracks**, so the linear enum was widened by exactly one member,
`CreationStatus.NARRATION`, rather than redesigned:

- `NARRATION_ALLOWED = {scripting, scenes, assets, narration, failed}` — A5 runs
  from any state at or after scripting and never requires visual assets.
- `ASSETS_ALLOWED` **unchanged** (`{scenes, assets, failed}`) — deliberately
  still excludes `narration`, so A4 never depends on narration.
- Two tests pin both directions of that independence.

**Implemented:**
- `models/creation.py` — `NarrationAssetStatus` (`pending`/`ready`/`failed`)
  and `NarrationAsset` (`narration_assets`): sequence, status, provider,
  provider_asset_id, storage_key, voice_id, duration_seconds, audio_format,
  sample_rate, channels, language, error fields, timestamps. `script_section_id`
  is nullable and **not** unique (collection relationship on `ScriptSection`).
- `pipeline/narration/` (new) — `provider.py` (`NarrationProvider` ABC +
  `NarrationRequest`/`NarrationResult`, with optional `audio_bytes`),
  `spec.py` (`build_narration_spec`, `KIDS_NARRATION_GUIDANCE`,
  `KIDS_DEFAULT_VOICES`, audio defaults), `errors.py` (5 domain errors).
- `planning/service.py` — `generate_narration()` + `_call_narration_provider()` +
  `_persist_narration_bytes()`; optional `storage=` constructor arg (default
  `None`, so all A1–A4 callers are unchanged).
- `api/creation.py` — `POST/GET /projects/{id}/narration`; `schemas/creation.py` —
  `NarrationAssetResponse` + `narration_assets` on the detail response;
  `api/deps.py` — `get_narration_provider()` DI seam; `main.py` — app-level
  503 handler for `NarrationProviderConfigurationError` (mirrors `LLMError`
  and `VisualProviderConfigurationError`).
- Config: `CLIPMINER_NARRATION_PROVIDER=none`, `_LANGUAGE=en`, `_FORMAT=wav`,
  `_SAMPLE_RATE=48000`, `_CHANNELS=1`, `_VOICE=` (blank = age-appropriate
  default). `ensure_storage_dirs()` gained `narration/`.
- CLI: `dev_creation_step.py` gains `narration` (both argument orders).

**Provider-neutral, no vendor chosen:** no TTS vendor is implemented or named.
A future provider only implements `NarrationProvider.generate` and a branch in
`get_narration_provider`; `NarrationAsset`, the service, and the API contracts
stay untouched. Tests use injected fakes only — no network, no API key.

**NarrationSpecification:** deterministic, pure code, no LLM/vendor/audio
processing. **Narration text passes through verbatim** (never rewritten or
translated); age target drives speaking-style guidance and the default voice
reference, which an explicit `CLIPMINER_NARRATION_VOICE` overrides. This is
guidance only — **A5 makes no safety claim**; that belongs to the shared Kids
Safety Validation stage.

**Storage (existing `StorageBackend` only):** a provider returning
`audio_bytes` is written via `save_stream()` under `narration/` and only the
storage-relative key is persisted; a provider returning an external reference
records `provider_asset_id` with `storage_key` null. No audio is stored in the
database and no second filesystem abstraction exists. A missing backend with
inline bytes fails cleanly (`narration_storage_unavailable`).

**Atomic failure semantics (as with A4):** audio is generated and normalized
before any row is persisted; a failure on section 2 of 2 leaves **zero** rows
(tested), and the project is marked `failed` rather than partially successful.

**Validation (re-run and verified):**
- A5 tests in isolation: **47 passed** (7 provider, 10 spec, 20 service,
  10 API).
- A1–A4 regression: **128 passed, 0 failed.**
- Full suite: **255 passed / 36 failed.** Before A5 it was 208/36 — the same
  36 pre-existing environmental failures, unchanged in identity and count
  (all `FfmpegNotAvailableError`, the 10 Phase 1–3 files). **Zero failures in
  any creation/scene/visual/narration test.**
- Two tests were corrected during implementation (both were test bugs, not
  implementation defects): a POSIX-only `storage_key` assertion now checks the
  resolved path (the existing backend joins with the OS separator), and the
  A4-independence test now creates scenes first so it reaches the status guard.
- No real paid TTS call; no FFmpeg (`ffmpeg`/`ffprobe`/`subprocess` appear
  zero times in `pipeline/narration/`); no subtitles, music/SFX, composition,
  rendering, publishing, or scheduling. Creation tables are exactly
  `content_plans, creation_projects, narration_assets, scenes,
  script_sections, visual_assets`.

## A6 — Composition specification (2026-10-14) — implemented & tested

Sixth and final milestone of the Autonomous Creation Mode's pre-render
chain (primary path). Consumes scenes + READY visual assets + READY
narration assets and produces a **composition specification**: canvas,
per-scene timing, visual/narration references, placement geometry, and
transitions — **data only, no rendering**. A6 only: no FFmpeg, no video
file, no captions, music, safety check, or publishing.

**No state-machine change:** `CreationStatus.COMPOSING` was already in the
enum (and `COMPOSITION_ALLOWED_STATUSES = {assets, narration, composing,
failed}` already in the service). Composition reads artifacts, not order,
so both A4/A5 production orders compose; the public stages only permit
visuals→narration, and a test pins that the reverse order is
unconstructible through them (seeded directly instead).

**Implemented (was partially present, now completed):**

- `pipeline/composition/service.py` — the missing `_resolve_segments()`
  (the single method `compose()` called but that never existed, so every
  composition raised `AttributeError`): per-scene timing via
  `resolve_segment_duration` (narration duration → scene timing →
  configured fallback; the script estimate is never consulted), contiguous
  layout (segment N+1 starts where N ends), full-frame cover placement,
  `cut` transitions (segment 0 always `cut`). Plus a flush-ordering fix:
  `project.composition = None; flush()` before assigning the replacement,
  so re-compose never trips the not-null FK on the orphaned row.
- `pipeline/composition/spec.py`, `errors.py`, `models` (`Composition` /
  `CompositionSegment` + statuses), `schemas`, `api/creation.py`
  (`POST /projects/{id}/compose`, `GET /projects/{id}/composition`), and
  the A6 config block were already in place and are unchanged.
- CLI: `dev_creation_step.py` gains `compose` (was listed in `STAGES` but
  fell through to the narration branch — running `compose` used to run
  narration). Needs no provider; prints the composition + segments.

**Validation:**

- A6 tests in isolation: **34 passed** (11 spec, 15 service, 8 API).
- A1–A5 regression: **144 passed, 0 failed** (all creation/scene/visual/
  narration/composition tests).
- Full suite: **289 passed / 36 failed.** Before A6 it was 255/36 — the
  same 36 pre-existing environmental failures, unchanged in identity and
  count (all `FfmpegNotAvailableError`, the 10 Phase 1–3 files). **Zero
  failures in any creation test.**
- Three tests were corrected during implementation (all test bugs, not
  implementation defects): the reverse-order test now seeds rows directly
  (the stages only permit visuals→narration), the scenes-only compose test
  expects the status guard's `invalid_project_state` (it fires before the
  artifact checks), and the reverse-order fixture sets the honest `assets`
  status (seeded rows never advanced the machine).
- No FFmpeg (`ffmpeg`/`ffprobe`/`subprocess` appear zero times in
  `pipeline/composition/`); no captions, music/SFX, safety scoring,
  rendering, publishing, or scheduling. Creation tables are exactly
  `compositions, composition_segments, content_plans, creation_projects,
  narration_assets, scenes, script_sections, visual_assets`.

Next: the shared spine — kids-safety validation → render → metadata →
publish queue → publisher (→ optional scheduler) per
`docs/kids-shorts-workflow.md` §§6–10. A6's `Composition` is the exact
input render consumes.
