# Kids Content Workflow — Two Creation Paths (Design & Phase Plan)

**Status:** Design / planning only. **No implementation.** Nothing in this
document is built yet; there are no new modules, endpoints, models, or
scheduled jobs behind any of it. **No Phase 1–3 code is modified.**

**Companion to:** `docs/architecture.md` Section 1.1 (kids-first content
requirement + the two content-creation modes).

**This product has two creation paths:**

| Path | Input | Status |
|---|---|---|
| **1. Autonomous Creation Mode** | A **topic / idea** (no source video) | **PRIMARY new product goal.** Fully designed here; not built. |
| **2. Repurpose Mode** | Existing long-form video you own / authorized YouTube source | Pipeline exists through Phase 3; its downstream (Phases 4–10) is designed here, not built. |

**Primary goal — the Autonomous Kids Content Creation Pipeline:** give the
system a topic, and it writes a kids-friendly script, breaks it into scenes,
generates/selects visuals, narrates it (TTS), captions it, composes a 9:16
Short, validates it for kid-safety, renders it, generates metadata, and —
only when auto mode is explicitly enabled — publishes it to the configured
YouTube channel on an optional schedule.

**Desired end state (the product in one sentence):**
> *Give ClipMiner Studio a topic → it automatically creates a kids-friendly
> Short → validates it → renders it → and, when auto mode is enabled,
> publishes it to the configured YouTube channel.*

**Shared spine:** both paths converge on the same downstream services —
kids-safety validation → render → metadata → publish queue → publisher (→
optional scheduler). Publishing is its own domain supporting **off /
manual / review / auto** modes, where `auto` requires explicit,
config-level opt-in (Section 10).

---

## 1. Goals, scope, non-goals

### 1.1 Primary goal — Autonomous Kids Content Creation

The primary new product goal is the **Autonomous Kids Content Creation
Pipeline**: a topic is the only required input, and the system produces a
finished, kid-safe Short end-to-end.

```
TOPIC / IDEA
  → kids-safe content planning
  → script generation
  → scene breakdown (parser)
  → visual generation / asset selection
  → AI narration (TTS)
  → captions
  → 9:16 composition
  → kids-safety validation
  → render
  → metadata generation
  → publishing queue
  → automatic YouTube Shorts publishing
  → optional scheduling
```

Given a topic, the system automatically creates a kids-friendly Short,
validates it, renders it, and — only when auto mode is enabled — publishes
it to the configured YouTube channel.

### 1.2 Secondary goal — Repurpose Mode

The existing long-form pipeline (Phases 1–3, already implemented and **not
modified** by this design) remains a **separate creation path**: an existing
video you own or are authorized to use is transcribed, mined for candidate
moments, scored, cut, reformatted, validated, and (optionally) published.

```
Existing video / authorized YouTube source
  → transcription
  → candidate detection
  → scoring
  → clip generation
  → short-form (9:16 + captions) processing
  → kids-safety validation
  → render
  → metadata
  → publish queue → publisher (→ optional schedule)
```

### 1.3 Shared goals (both paths)

- Produce finished, ready-to-post **9:16 Shorts for a children's audience**.
- Screen every generated text/audio/visual artifact against an explicit,
  **age-range-targeted** safety policy *before* it can be published.
- Keep **publishing as a separate, swappable domain** with four modes
  (`off` / `manual` / `review` / `auto`) and no coupling to rendering.
- Make every stage independently runnable from the CLI and independently
  testable, matching the Phase 1–3 pattern.

### 1.4 In scope (this plan)

Both paths' complete designs: the Autonomous generation stages (planning,
script, scenes, visuals, TTS, composition) **and** the Repurpose downstream
stages (clip generation, vertical formatting), plus the **shared** stages
(captions, kids-safety validation, render, metadata → publish queue →
YouTube publisher → scheduler). Plus the data / API / config / CLI
contracts for all of the above.

### 1.5 Out of scope (explicitly, for now)

- **Implementation of any of the above** — this document is design only,
  and nothing is built until the revised design is approved.
- Concrete third-party **vendor** choices for the generation stages (which
  image/video-generation vendor, which TTS vendor). The *interfaces*
  (`VisualProvider`, `TTSProvider`) are specified; the *vendors* are
  deferred (Section 12).
- Multi-channel / multi-tenant accounts, auth, billing.
- Analytics and the Phase 8–9 learning loop.
- Any attempt to bypass platform limits (quota, channel verification,
  DRM, download restrictions).

### 1.6 Design principles (inherited from Phases 1–3)

- Each stage consumes the previous stage's structured output and nothing
  else.
- One `Service` orchestrator per stage + a domain `errors.py`, mirroring
  `pipeline/transcription/service.py` and `pipeline/candidates/service.py`.
- Implementation behind an ABC where it may change (`StorageBackend`,
  `LLMProvider`, `TranscriptionBackend` → new `PlatformPublisher`).
- Configuration is env-var-only with safe defaults (nothing external
  happens unless explicitly enabled — the `CLIPMINER_LLM_PROVIDER=none`
  precedent).
- **Human approval is the default; full automation is opt-in.**

---

## 2. Compliance & platform constraints (design-around, not optional)

Verified against current Google documentation. These are external hard
limits; the architecture must accommodate them rather than assume them away.

### 2.1 "Made for kids" is legally mandatory (COPPA)

If content is directed at children, the operator is **legally required** to
declare it, regardless of location. The YouTube Data API exposes this as
`status.selfDeclaredMadeForKids` (per video) or a channel-level audience
setting. Consequences of the flag being set: **comments, personalized ads,
notifications, end screens, and several other features are disabled.**
Mislabeling carries legal exposure and enforcement risk. The system must
**never** describe content as "safe for all children" — it targets an
explicit age range and reports scoped checks (already a locked principle in
`architecture.md` Section 1.1.2).

### 2.2 Upload quota is the throughput ceiling

`videos.insert` has its **own daily quota bucket** (~**100 uploads/day** by
default) separate from the general **10,000 units/day** allocation for other
endpoints. The `PublishQueue` must therefore (a) treat quota as a
first-class, configurable limit, (b) schedule uploads within it, and
(c) surface a clear "rejected by quota" state rather than retrying blindly.
*Exact bucket size must be confirmed for the operator's own Google Cloud
project before enabling automatic mode.*

### 2.3 AI-content disclosure

Disclosure is required when AI **meaningfully alters or generates
photorealistic** content (a real person appearing to do/say something they
didn't; altered footage of a real event; a realistic scene that didn't
occur). 2D / clearly-animated children's content is generally **not**
photorealistic, so the label is usually not mandatory — but YouTube may
auto-apply a label (notably when C2PA metadata is present). Plan: model
disclosure as an explicit, recorded attribute on the publish payload; the
default for clearly-animated kids content may be "not required", recorded
with rationale; and the API's current support for setting it must be
verified before implementation (it has historically been a Studio-side
field, not fully exposed by `videos.insert`).

### 2.4 Inauthentic / mass-produced content policy

YouTube's monetization policy targets templated, repetitive, mass-produced
uploads. A "same template × hundreds of videos" auto-poster is exactly the
target. This is a **monetization/reach** risk (not an upload blocker) and is
the strongest product argument for the **review-before-publish** default and
for content variation.

### 2.5 New-channel limits

New/unverified channels are throttled (upload limits; uploads may stay
private/unlisted until verification). Unattended auto-posting onto a
brand-new channel will hit this immediately — another reason to start in
generate-only / review mode.

---

## 3. End-to-end pipeline stages

Both creation paths share the same downstream half of the pipeline; they
differ only in how a "candidate short" is produced. "EXISTS" = already
implemented (and **not modified** by this design); everything else is
proposed and not built.

### 3.1 Autonomous Creation Mode stage map (PRIMARY path)

```
[SOURCE]  topic / idea (free text) — the ONLY required input       NEW
        │
[A1] Content planning   topic → kids-safe content plan / beats      NEW  pipeline/planning/
        │
[A2] Script generation  plan → kids-appropriate script              NEW  pipeline/script/
        │
[A3] Scene parser       script → ordered scenes + visual briefs     NEW  pipeline/scenes/
        │
[A4] Visual assets      generate and/or select a visual per scene   NEW  pipeline/visuals/
        │
[A5] Narration (TTS)    per-scene narration audio + music bed       NEW  pipeline/tts/
        │
[A6] Composition        scenes + narration + captions → 9:16 master NEW  pipeline/compose/
        │
        └───────────► converge on the SHARED SPINE (Section 3.3)
```

### 3.2 Repurpose Mode stage map (secondary path)

```
[SOURCE]  long-form video you own / authorized YouTube URL          EXISTS (Phase 1)
        │
[1] Ingestion      validate / store / ffprobe metadata               EXISTS  pipeline/ingestion/
        │
[2] Transcription  audio → timed segments                            EXISTS  pipeline/transcription/
        │
[3] Candidate      transcript → CandidateMoment list                 EXISTS  pipeline/candidates/
    detection
        │
[4] Scoring &      kids-suitability as a SEPARATE dimension          NEW     pipeline/scoring/
    ranking        from engagement; versioned weights
        │
[5] Clip generation (start,end)+source → validated raw .mp4          NEW     pipeline/clipgen/
        │
[6] Short-form edit 1080x1920 + burned captions                      NEW     pipeline/shortform/
        │
        └───────────► converge on the SHARED SPINE (Section 3.3)
```

### 3.3 Shared spine (both paths)

```
[safety]  Kids-safety validation  text + audio + visual + render     NEW  pipeline/validation/
        │
[render]  Render to a publishable .mp4 (9:16, Shorts-eligible)       NEW  pipeline/render/
        │
[meta]    Metadata: title / description / tags / thumbnail           NEW  pipeline/publish/metadata.py
        │
[publish] PUBLISH DOMAIN: queue + publisher (off|manual|review|auto) NEW  pipeline/publish/
        │
[yt]      Publish → YouTube Data API v3 (OAuth2, resumable upload)   NEW  pipeline/publish/youtube.py
        │
[sched]   Optional scheduler (auto mode only)                        NEW  pipeline/publish/scheduler.py
```

**Convergence point:** both paths emit a finished 9:16 render recorded as a
`Clip` (`kind = vertical`). Repurpose clips carry `video_asset_id`;
autonomous clips carry `creation_project_id` (Section 5.5). Everything from
`[safety]` onward is **path-agnostic** — nothing downstream may assume a
source video, a transcript, or a `CandidateMoment` exists.

**Laziness rule (kept from the Phase 0 spec):** in Repurpose Mode, steps 1–3
run once per source and steps 5+ run only for selected candidates; in
Autonomous Mode each generation stage runs once per project.

**Stage → module map (both paths)**

| Stage | Path | Module | ABC / swap point |
|---|---|---|---|
| Content planning | Autonomous | `pipeline/planning/` | `LLMProvider` (exists) |
| Script generation | Autonomous | `pipeline/script/` | `LLMProvider` (exists) |
| Scene parser | Autonomous | `pipeline/scenes/` | `LLMProvider` + deterministic parser |
| Visual assets | Autonomous | `pipeline/visuals/` | `VisualProvider` ABC (new) |
| Narration (TTS) | Autonomous | `pipeline/tts/` | `TTSProvider` ABC (new) |
| Composition | Autonomous | `pipeline/compose/` | ffmpeg timeline |
| Ingestion | Repurpose | `pipeline/ingestion/` | `IngestionSource` (exists) |
| Transcription | Repurpose | `pipeline/transcription/` | `TranscriptionBackend` (exists) |
| Candidate detection | Repurpose | `pipeline/candidates/` | `CandidateDetector` (exists) |
| Scoring/ranking | Repurpose | `pipeline/scoring/` | `scoring/rules.py`, `weights.py`, `explain.py` |
| Clip generation | Repurpose | `pipeline/clipgen/` | ffmpeg subprocess (`ffmpeg_cut.py`) |
| Vertical format | Repurpose | `pipeline/shortform/vertical_format.py` | ffmpeg |
| Captions | Shared | `pipeline/shortform/captions.py` | deterministic |
| Kids-safety gate | Shared | `pipeline/validation/kids_safety.py` | `LLMProvider` (exists) + blocklist |
| Technical validation | Shared | `pipeline/validation/technical.py` | ffprobe |
| Render | Shared | `pipeline/render/` | ffmpeg |
| Metadata | Shared | `pipeline/publish/metadata.py` | `LLMProvider` |
| Publish queue | Shared | `pipeline/publish/queue.py` | `PublishQueue`, modes |
| Publisher | Shared | `pipeline/publish/publisher.py` | `PlatformPublisher` ABC |
| YouTube publisher | Shared | `pipeline/publish/youtube.py` | `YouTubePublisher` |
| Scheduler | Shared | `pipeline/publish/scheduler.py` | optional worker |

---

## 4. The two creation modes

### 4.1 Autonomous Creation Mode (PRIMARY new product goal)

Input: **a topic/idea** — the only thing a user must provide. The system
does the rest (Section 3.1). This is the primary long-term goal of ClipMiner
Studio; its modules, contracts, interfaces, and phases are specified in
Sections 5.5, 6.4, 7.1, 8, 9.2 and 12.

Required capabilities, in order:
1. **Kids-safe content planning** — turn a topic into a plan with explicit
   age-appropriate beats, scope, and exclusions.
2. **Script generation** — a kids-appropriate narration script.
3. **Scene breakdown** — parse the script into ordered scenes, each with a
   narration span and a visual brief.
4. **Visual generation/selection** — produce or select a visual per scene.
5. **TTS narration** — synthesize narration audio per scene (plus optional
   background audio).
6. **Captions** — timed captions derived from the narration.
7. **9:16 composition** — assemble scenes + narration + captions into one
   vertical master.
Then the shared spine (Section 3.3): **kids-safety validation → render →
metadata → publish queue → publisher → optional scheduler**.

### 4.2 Repurpose Mode (secondary path, extends Phases 1–3)

Input: an existing long-form video the operator owns or is authorized to
repurpose (`rights_confirmed` is already enforced for YouTube ingestion in
Phase 1). The pipeline through candidate detection **already exists** and is
**not modified** by this design; Phases 4–5 (Section 9.1) add the
downstream half, which then joins the shared spine. Output is N finished
Shorts.

### 4.3 Why one shared spine

Both modes must end at the same contract — "a finished, validated 9:16
render plus its metadata" — so that **validation, rendering, and publishing
are written once** and are provably mode-agnostic. This is why the safety
gate, renderer, metadata generator, publish queue, publisher, and scheduler
all live outside the mode-specific packages (Section 3.3), and why the
publish domain may never import anything from `pipeline/planning/`,
`pipeline/script/`, `pipeline/scenes/`, `pipeline/candidates/`, etc.

---

## 5. Data model contracts (SQLAlchemy, SQLite-now / Postgres-compatible)

New models in `app/models/`. Same shape conventions as
`VideoAsset` / `CandidateDetectionRun`: 32-char hex UUID string PK,
`created_at`/`updated_at` timezone-aware, an enum `status`, nullable
`error_code`/`error_message`, and a `mark_failed(code, message)` helper.
No SAEnum values beyond what SQLite/Postgres both support.

### 5.1 `Clip` (`clips`)

The request for a cut + its validated render metadata. One row per
(candidate, variant).

| Column | Type | Notes |
|---|---|---|
| `id` | String(32) PK | uuid4 hex |
| `video_asset_id` | FK `video_assets.id` | source long-form asset |
| `candidate_id` | FK `candidate_moments.id`, nullable | null for non-candidate/autonomous clips |
| `parent_clip_id` | FK `clips.id`, nullable | for vertical variants of a raw cut |
| `sequence` | Integer | ordering within a batch |
| `start_time` / `end_time` | Float | requested cut window (seconds) |
| `duration_seconds` | Float | derived, `end_time - start_time` |
| `kind` | Enum `ClipKind` | `raw` \| `vertical` |
| `status` | Enum `ClipStatus` | `pending` \| `rendering` \| `ready` \| `failed` |
| `local_path` | String(1024), nullable | storage-relative render path |
| `width` / `height` / `fps` | Integer/Integer/Float, nullable | from ffprobe on the render |
| `has_audio` | Boolean, nullable | render QA |
| `error_code` / `error_message` | String, nullable | domain failure |
| `created_at` / `updated_at` | DateTime(tz) | as elsewhere |

`ClipKind`: `raw` (Phase 4 precise cut) vs `vertical` (Phase 5 9:16 +
captions). Vertical variants point at their raw parent via `parent_clip_id`.

### 5.2 `ClipCaption` (`clip_captions`)

Caption segments burned into a vertical clip, derived from the existing
`Transcript` segments overlapping the window (no re-transcription — the
Phase 0 spec explicitly reuses the transcript).

| Column | Type | Notes |
|---|---|---|
| `id` | String(32) PK | |
| `clip_id` | FK `clips.id` | the vertical clip |
| `sequence` | Integer | display order |
| `start_time` / `end_time` | Float | **clip-relative** seconds |
| `text` | Text | caption line |

### 5.3 `PublishChannel` (`publish_channels`)

A destination channel and its OAuth connection metadata. **No secrets are
stored here** — only a reference to where the refresh token lives
(env var / external secret), matching the "no secrets hard-coded or in the
DB" rule.

| Column | Type | Notes |
|---|---|---|
| `id` | String(32) PK | |
| `platform` | Enum `PublishPlatform` | `youtube` (only value for now) |
| `display_name` | String(256) | operator label |
| `external_channel_id` | String(64), nullable | YouTube channel id, once known |
| `credential_ref` | String(256) | name of the env var / secret holding the refresh token |
| `default_made_for_kids` | Boolean | channel-level default audience flag |
| `is_enabled` | Boolean | kill switch |
| `created_at` / `updated_at` | DateTime(tz) | |

### 5.4 `PublishJob` (`publish_jobs`)

One attempt to publish one clip to one channel.

| Column | Type | Notes |
|---|---|---|
| `id` | String(32) PK | |
| `clip_id` | FK `clips.id` | the vertical clip being published |
| `channel_id` | FK `publish_channels.id` | destination |
| `status` | Enum `PublishStatus` | `draft` \| `pending_review` \| `approved` \| `uploading` \| `published` \| `failed` \| `rejected` |
| `mode` | Enum `PublishMode` | the mode active when queued |
| `title` / `description` | String(256) / Text | metadata snapshot at queue time |
| `tags_json` | Text | JSON array (SQLite-safe; no JSONB) |
| `made_for_kids` | Boolean | resolved audience flag sent to the platform |
| `ai_disclosure` | Enum `AiDisclosure` | `not_required` \| `required` \| `set` |
| `scheduled_for` | DateTime(tz), nullable | intended publish time (auto mode) |
| `external_video_id` | String(32), nullable | YouTube video id after upload |
| `external_url` | String(512), nullable | watch/shorts URL after upload |
| `attempts` | Integer | retry counter |
| `error_code` / `error_message` | String, nullable | |
| `created_at` / `updated_at` / `published_at` | DateTime(tz) | `published_at` nullable |

**Uniqueness:** `(clip_id, channel_id)` unique — re-queueing a clip to the
same channel updates the existing job rather than creating a duplicate
(mirrors the `video_asset_id`-unique pattern in Phases 2–3).

`PublishStatus` state machine:
`draft → pending_review → approved → uploading → published`
with `failed` and `rejected` as terminals reachable from the pre-upload
states.

### 5.5 Autonomous Creation Mode models (new)

Same conventions as above. These carry generation-time state. The
text-generation stages reuse the existing `LLMProvider`; the visual and TTS
stages use new ABCs (Section 12).

**`CreationProject` (`creation_projects`)** — one topic → one Short.

| Column | Type | Notes |
|---|---|---|
| `id` | String(32) PK | |
| `topic` | Text | the operator's input topic/idea |
| `age_target` | String(32) | e.g. `preschool` — drives the safety policy |
| `mode` | Enum `CreationMode` | `autonomous` (reserved value for future `repurpose`-originated projects) |
| `status` | Enum `CreationStatus` | `draft` \| `planning` \| `scripting` \| `scenes` \| `assets` \| `composing` \| `validating` \| `rendering` \| `ready` \| `failed` |
| `llm_provider` / `llm_model` | String, nullable | reproducibility, as in Phase 3 |
| `error_code` / `error_message` | String, nullable | |
| `created_at` / `updated_at` | DateTime(tz) | |

**`ScriptSection` (`script_sections`)** — the plan/script, in order.

| Column | Type | Notes |
|---|---|---|
| `id` | String(32) PK | |
| `project_id` | FK `creation_projects.id` | |
| `sequence` | Integer | |
| `heading` | String(256) | beat/section title |
| `narration` | Text | kids-appropriate narration text |
| `estimated_seconds` | Float, nullable | planning estimate |

**`Scene` (`scenes`)** — a parsed scene within a section.

| Column | Type | Notes |
|---|---|---|
| `id` | String(32) PK | |
| `project_id` | FK `creation_projects.id` | |
| `script_section_id` | FK `script_sections.id`, nullable | |
| `sequence` | Integer | |
| `narration_text` | Text | text for this scene |
| `start_time` / `end_time` | Float, nullable | filled at composition time |
| `visual_brief` | Text | what the scene should show |
| `status` | Enum `SceneStatus` | `pending` \| `assets_ready` \| `failed` |

**`VisualAsset` (`visual_assets`)** — generated or selected visual per scene.

| Column | Type | Notes |
|---|---|---|
| `id` | String(32) PK | |
| `scene_id` | FK `scenes.id` | |
| `provider` | String(64) | which `VisualProvider` produced it |
| `kind` | Enum `VisualKind` | `generated_image` \| `generated_video` \| `selected_asset` |
| `prompt` | Text, nullable | generation prompt (reproducibility) |
| `local_path` | String(1024), nullable | storage-relative |
| `width` / `height` | Integer, nullable | |
| `status` | Enum `AssetStatus` | `pending` \| `ready` \| `failed` |

**`NarrationAsset` (`narration_assets`)** — TTS output per scene.

| Column | Type | Notes |
|---|---|---|
| `id` | String(32) PK | |
| `scene_id` | FK `scenes.id` | |
| `provider` | String(64) | which `TTSProvider` |
| `voice_id` | String(64) | |
| `local_path` | String(1024), nullable | storage-relative |
| `duration_seconds` | Float, nullable | |
| `status` | Enum `AssetStatus` | `pending` \| `ready` \| `failed` |

**`Composition` (`compositions`)** — the assembled timeline.

| Column | Type | Notes |
|---|---|---|
| `id` | String(32) PK | |
| `project_id` | FK `creation_projects.id`, unique | |
| `width` / `height` / `fps` | Integer/Integer/Float | 1080×1920 by default |
| `background_audio_ref` | String(1024), nullable | music bed |
| `status` | Enum `CompositionStatus` | `pending` \| `ready` \| `failed` |
| `render_clip_id` | FK `clips.id`, nullable | the finished `Clip` (kind=`vertical`) |

**Revision to `Clip` (Section 5.1) for convergence:** so both paths emit the
same publishable artifact, `Clip.video_asset_id` becomes **nullable** and a
nullable `Clip.creation_project_id` FK is added, with a CHECK constraint
that **exactly one** of the two is set. Design change only; no existing code
is touched. The publish domain (`PublishJob.clip_id`) is unchanged and is
therefore already mode-agnostic.

---

## 6. API contracts (FastAPI)

New routers in `app/api/`, registered in `app/main.py` alongside the
existing three. Same conventions: Pydantic response models in
`app/schemas/`, `Depends(get_session)`, domain exceptions mapped to clean
error bodies (`{"error_code", "message"}`), synchronous like Phases 1–3
(no job queue yet — the Phase 2/3 decision stands until upload volume
justifies changing it).

### 6.1 Clips

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/videos/{video_id}/clips` | Generate a raw clip for a candidate (`{"candidate_id"}`) or explicit window |
| GET | `/api/videos/{video_id}/clips` | List clips for a source video |
| GET | `/api/clips/{clip_id}` | Fetch a clip record |
| POST | `/api/clips/{clip_id}/render` | Produce the vertical 9:16 + captions variant |
| GET | `/api/clips/{clip_id}/captions` | Fetch derived caption segments |

**POST `/api/videos/{video_id}/clips`** request:
```json
{ "candidate_id": "…" }
```
or, for an explicit window:
```json
{ "start_time": 12.5, "end_time": 41.0, "title": "optional" }
```
Response: `ClipResponse` (id, kind, status, duration, local_path ref,
metadata). A failed render returns HTTP 200 with `status:"failed"` +
`error_code` (mirroring `CandidateDetectionRun`'s failed-run-as-200
convention), not a 5xx.

### 6.2 Publish

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/publish/channels` | List configured channels |
| POST | `/api/publish/channels` | Register/update a channel (no secret material in the body — only `credential_ref`) |
| POST | `/api/clips/{clip_id}/publish` | Queue a clip to a channel (`{"channel_id", "mode"?, "title"?, "description"?, "tags"?}`) |
| GET | `/api/publish/jobs` | List jobs, filter by `status`/`channel_id` |
| GET | `/api/publish/jobs/{job_id}` | Fetch a job |
| POST | `/api/publish/jobs/{job_id}/approve` | Approve a `pending_review` job (review mode) |
| POST | `/api/publish/jobs/{job_id}/reject` | Reject a `pending_review` job |
| POST | `/api/publish/jobs/{job_id}/run` | Execute an `approved` job now (upload) |

**`ClipResponse`** (Pydantic, `from_attributes = True`):
`id, video_asset_id, candidate_id, parent_clip_id, sequence, start_time,
end_time, duration_seconds, kind, status, local_path, width, height, fps,
has_audio, error_code, error_message, created_at, updated_at`.

**`PublishJobResponse`:**
`id, clip_id, channel_id, status, mode, title, description, tags, made_for_kids,
ai_disclosure, scheduled_for, external_video_id, external_url, attempts,
error_code, error_message, created_at, updated_at, published_at`.

### 6.3 Error handling

- `ClipGenerationError`, `ClipRenderError`, `ValidationError`,
  `PublishError`, `PlatformAuthError`, `QuotaExceededError` — each a
  domain exception in the relevant `errors.py`, surfaced via an
  app-level `@app.exception_handler` (the `LLMError` pattern already in
  `main.py`) so dependencies stay override-able in tests.

### 6.4 Autonomous creation

Stepwise endpoints (each stage independently re-runnable, mirroring the CLI
steps in Section 8):

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/creation/projects` | Create a project (`{"topic", "age_target"?}`) |
| GET | `/api/creation/projects` | List projects |
| GET | `/api/creation/projects/{id}` | Fetch a project + its stage status |
| POST | `/api/creation/projects/{id}/plan` | Run content planning (A1) |
| POST | `/api/creation/projects/{id}/script` | Run script generation (A2) |
| POST | `/api/creation/projects/{id}/scenes` | Run scene parsing (A3) |
| POST | `/api/creation/projects/{id}/assets` | Run visual + TTS generation (A4–A5) |
| POST | `/api/creation/projects/{id}/compose` | Build the 9:16 composition (A6) |
| POST | `/api/creation/projects/{id}/validate` | Run kids-safety validation |
| POST | `/api/creation/projects/{id}/render` | Render → a `Clip` (`kind=vertical`) |
| POST | `/api/creation/projects/{id}/run` | Run the whole chain (generate→render; no publish) |

Publishing then uses the **same** endpoints as Repurpose Mode
(`/api/clips/{clip_id}/publish`, Section 6.2) — the publish API never needs
to know which mode produced the clip. A failed autonomous stage returns
HTTP 200 with `status:"failed"` + `error_code` on the `CreationProject`
(the Phase 3 failed-run convention), not a 5xx.

**`CreationProjectResponse`:** `id, topic, age_target, mode, status,
llm_provider, llm_model, error_code, error_message, created_at, updated_at`,
plus nested `sections`/`scenes`/`assets` summaries as the design firms up.

---

## 7. Configuration contract (`backend/.env.example`)

New variables, all **inert by default** (nothing publishes unless enabled).
Naming follows the existing `CLIPMINER_*` scheme.

| Variable | Default | Purpose |
|---|---|---|
| `CLIPMINER_AGE_TARGET` | `preschool` | Audience bucket used by the kids-safety gate; drives which rules apply |
| `CLIPMINER_KIDS_STRICT` | `true` | When true, a candidate that fails the safety gate is excluded, not just flagged |
| `CLIPMINER_SHORTS_MAX_SECONDS` | `180` | Eligibility cap for a piece of content to count as a Short |
| `CLIPMINER_SHORTS_WIDTH` / `_HEIGHT` | `1080` / `1920` | Vertical target resolution |
| `CLIPMINER_CLIP_VIDEO_CODEC` / `_CRF` / `_PRESET` | `libx264` / `20` / `medium` | Render encode settings |
| `CLIPMINER_CAPTIONS_ENABLED` | `true` | Burn captions into vertical renders |
| `CLIPMINER_CAPTIONS_STYLE` | `kids_default` | Named caption style (ass file / drawtext preset) |
| `CLIPMINER_PUBLISH_MODE` | `off` | `off` \| `manual` \| `review` \| `auto` — master switch for the publish domain |
| `CLIPMINER_PUBLISH_MAX_PER_DAY` | `6` | Queue-level quota guard (see Section 2.2) |
| `CLIPMINER_YOUTUBE_OAUTH_CLIENT_ID` | — | OAuth client id (`youtube.upload` scope) |
| `CLIPMINER_YOUTUBE_OAUTH_CLIENT_SECRET` | — | OAuth client secret |
| `CLIPMINER_YOUTUBE_OAUTH_REFRESH_TOKEN` | — | Refresh token from a one-time consent |
| `CLIPMINER_YOUTUBE_MADE_FOR_KIDS` | `true` | Default `selfDeclaredMadeForKids` for this channel |
| `CLIPMINER_YOUTUBE_CATEGORY_ID` | `27` | Default category (27 = Education; `24` = Entertainment) |
| `CLIPMINER_YOUTUBE_PRIVACY_STATUS` | `private` | `private` \| `unlisted` \| `public` — **default `private`** so nothing goes public without intent |
| `CLIPMINER_PUBLISH_REQUIRE_APPROVAL` | `true` | When true, even `auto` mode queues as `pending_review` until approved |

**Security rule:** secrets (client secret, refresh token) are read from the
environment only; they are never written to the DB, logs, or `PublishJob`
rows. `PublishChannel.credential_ref` stores only the *name* of the env var.

### 7.1 Autonomous Creation Mode additions

New variables (all inert by default; nothing external happens unless a
provider is explicitly configured):

| Variable | Default | Purpose |
|---|---|---|
| `CLIPMINER_CREATION_ENABLED` | `false` | Master switch for Autonomous Creation Mode |
| `CLIPMINER_CREATION_TARGET_SECONDS` | `45` | Target Short length for composition |
| `CLIPMINER_SCRIPT_PROVIDER` | `none` | Reuses the LLM provider abstraction (`anthropic` when configured) |
| `CLIPMINER_VISUAL_PROVIDER` | `none` | `none` \| `selected_asset` \| `<generation-vendor>` — which `VisualProvider` |
| `CLIPMINER_VISUAL_STYLE` | `kids_cartoon` | Style hint passed to the visual provider |
| `CLIPMINER_TTS_PROVIDER` | `none` | `none` \| `<vendor>` — which `TTSProvider` |
| `CLIPMINER_TTS_VOICE_ID` | — | Narration voice |
| `CLIPMINER_MUSIC_DIR` | `storage/music` | Local, license-clear background-music library |
| `CLIPMINER_RENDER_FPS` | `30` | Composition/render frame rate |

Same security rule: provider credentials come from the environment only and
are never persisted to the DB or logs.

---

## 8. CLI contracts (`scripts/`, matching `dev_*.py`)

| Script | Purpose |
|---|---|
| `dev_generate_clips.py <video_id>` | Detect → score → safety-gate → cut raw clips for the top N; prints a table |
| `dev_render_short.py <clip_id>` | Render the vertical 9:16 + captions variant for one raw clip |
| `dev_publish.py <clip_id> --channel <id>` | Queue/publish one clip (honours `CLIPMINER_PUBLISH_MODE`) |
| `dev_run_shorts_pipeline.py <video_id>` | End-to-end: ingest→transcribe→detect→gate→score→cut→render (generate-only; no publish) |
| `dev_autocreate.py "<topic>" --age <bucket>` | Autonomous: run topic → validated 9:16 render end-to-end (no publish) |
| `dev_creation_step.py <project_id> <plan\|script\|scenes\|assets\|compose\|validate\|render>` | Run a single autonomous stage in isolation |

All four: `sys.path` insert of `backend/`, `configure_logging()`,
`settings.ensure_storage_dirs()`, `init_db()`, `session_scope()`, and
human-readable stdout with a non-zero exit on failure — same shape as the
existing `scripts/dev_run_pipeline.py`, `dev_transcribe.py`,
`dev_detect_candidates.py`.

---

## 9. Phase breakdown & exit criteria

Sized and ordered so each phase is independently shippable and testable
from the CLI, exactly like Phases 1–5 in `architecture.md` Section 5.

### 9.1 Repurpose Mode phases (secondary path)

### Phase 4 — Clip Generation (raw cuts)

- **Deliverable:** given `(video, start, end)`, a validated raw `.mp4`.
- **Modules:** `pipeline/clipgen/ffmpeg_cut.py`, `service.py`, `errors.py`;
  `models/clip.py` (raw half); `api/clips.py`; `scripts/dev_generate_clips.py`.
- **Exit criteria:** output duration within ±100 ms of request; audio/video
  in sync; file opens in a standard player; failures return a clean domain
  error, not a traceback.
- **Decision to make during this phase:** stream-copy (`-c copy`, fast,
  keyframe-aligned, less precise) vs re-encode (frame-accurate, slower) —
  benchmark both, document the choice (mirrors `architecture.md` risk #5).

### Phase 5 — Short-form Editing (vertical + captions)

- **Deliverable:** a 1080×1920 version of a clip with correctly timed
  burned-in captions.
- **Modules:** `pipeline/shortform/vertical_format.py`, `captions.py`;
  `models/clip.py` (vertical half) + `ClipCaption`; render endpoint;
  `scripts/dev_render_short.py`.
- **Exit criteria:** captions readable and correctly timed against the
  source; crop does not cut off the primary subject on test footage;
  output is a valid Shorts-eligible 9:16 file.
- **Deferred here on purpose:** speaker/face-aware cropping (documented as
  a later improvement, `architecture.md` risk #7). Start with a
  conservative, documented default crop.

### Phase 6 — Kids-safety gate + Validation

- **Deliverable:** every candidate and every rendered clip is screened
  against the configured age-range policy; results are recorded.
- **Modules:** `pipeline/validation/kids_safety.py`, `technical.py`,
  `errors.py`; models may gain a `safety_json`/`veto_reason` field.
- **Exit criteria:** a hand-built "should be blocked" fixture set is
  blocked and a "should pass" set is passed; the system never emits an
  unqualified "safe for all children" claim; every veto/defer decision is
  explainable.
- **Note:** this must run **before** anything reaches the publish queue.
  It is a gate, not an advisory.

### Phase 7 — Metadata & Thumbnail

- **Deliverable:** title, description, tags, and a thumbnail (frames or
  generated) for each clip, kids-appropriate by construction (subject to
  the same safety gate as the video).
- **Modules:** `pipeline/publish/metadata.py` (uses existing
  `LLMProvider`), optional thumbnail render in `pipeline/shortform/`.

### Phase 8 — Publish Queue (no external calls)

- **Deliverable:** `PublishJob` lifecycle with `manual` and `review` modes
  fully working, ending at `approved`. **No uploads yet.**
- **Modules:** `pipeline/publish/queue.py`, `service.py`, `errors.py`;
  `models/publish.py`; `api/publish.py`; `scripts/dev_publish.py`.
- **Exit criteria:** a clip can be queued, reviewed, approved, rejected;
  state transitions are enforced; re-queueing is idempotent.

### Phase 9 — YouTube Publisher (automatic mode)

- **Deliverable:** an `approved` job uploads via the YouTube Data API v3
  (OAuth2 refresh-token flow, resumable upload), setting
  `selfDeclaredMadeForKids` and honouring the configured privacy status.
- **Modules:** `pipeline/publish/publisher.py` (`PlatformPublisher` ABC),
  `pipeline/publish/youtube.py`; `PublishChannel`.
- **Exit criteria (requires the operator's own credentials):** a real
  upload of a test clip lands as `private` with the correct Made-for-Kids
  flag; quota exhaustion produces a clean `QuotaExceededError`; auth
  failure produces a clean `PlatformAuthError`; no secret is ever logged.
- **Blocked-in-sandbox note (expectation-setting):** like Phase 2's
  Whisper model and Phase 3's API key, this phase's real end-to-end test
  can only run in the operator's environment with real OAuth credentials.

### Phase 10 — Scheduler (unattended operation)

- **Deliverable:** optional background worker that drains the queue on a
  schedule within `CLIPMINER_PUBLISH_MAX_PER_DAY`, only when
  `CLIPMINER_PUBLISH_MODE=auto` **and** approval is satisfied.
- **Exit criteria:** never exceeds the daily cap; every skipped/blocked
  action is logged with a reason; a single config flag disables it.

**Shared downstream (Phases 6–10).** The kids-safety gate, metadata, publish
queue, YouTube publisher, and scheduler are **shared by both paths** and
specified once above. The Autonomous path adds the upstream generation
phases below, then reuses 6–10 unchanged.

### 9.2 Autonomous Creation Mode phases (the PRIMARY path)

These are the phases unique to the primary product goal, labelled `A1…A6`
(not 11+) to keep the two tracks visually separate. They converge into the
shared spine (Phases 6–10).

#### Phase A1 — Kids-safe content planning
- **Deliverable:** a topic → a structured content plan (beats, scope, target
  age, explicit exclusions).
- **Modules:** `pipeline/planning/` (`planner.py`, `service.py`, `errors.py`);
  `models/creation.py` (`CreationProject`, `ScriptSection`).
- **Exit criteria:** a plan is produced for N varied topics; every plan
  carries an age target and a written set of excluded themes; a topic that
  cannot be made age-appropriate is **refused with a reason**, not silently
  softened.

#### Phase A2 — Script generation
- **Deliverable:** content plan → kids-appropriate narration script.
- **Modules:** `pipeline/script/`.
- **Exit criteria:** script matches the plan, is age-appropriate by
  inspection, and passes the safety gate's text rules (Phase 6 semantics
  applied to text).

#### Phase A3 — Scene breakdown (parser)
- **Deliverable:** script → ordered scenes, each with narration text and a
  visual brief.
- **Modules:** `pipeline/scenes/`.
- **Exit criteria:** every narration sentence is covered by exactly one
  scene; scenes have a defined order; no orphaned or duplicated text.

#### Phase A4 — Visual generation / selection
- **Deliverable:** one visual (generated image/video, or a selected
  license-clear asset) per scene.
- **Modules:** `pipeline/visuals/` + `VisualProvider` ABC.
- **Exit criteria:** every scene has a visual at the target aspect ratio; the
  provider abstraction is proven by running with a stub `VisualProvider`;
  failures degrade to a deterministic placeholder, never a crash.

#### Phase A5 — Narration (TTS) + background audio
- **Deliverable:** per-scene narration audio; optional license-clear music
  bed.
- **Modules:** `pipeline/tts/` + `TTSProvider` ABC; `NarrationAsset`.
- **Exit criteria:** narration duration is measured and fed back to scene
  timing; a stub `TTSProvider` proves the abstraction; audio is
  kid-appropriate by inspection and by the safety gate.

#### Phase A6 — 9:16 composition
- **Deliverable:** scenes + narration + captions → a single 9:16 vertical
  master.
- **Modules:** `pipeline/compose/` (+ shared `pipeline/shortform/captions.py`);
  `Composition`, `Scene` timing.
- **Exit criteria:** output is a valid, Shorts-eligible 9:16 file within the
  configured target duration; narration/captions stay in sync; the
  composition is deterministic for fixed inputs.

#### Convergence into the shared spine

After A6, the autonomous render flows into **Phase 6** (kids-safety
validation — extended to also screen script/scene/visual/audio), then
**Phase 7** (metadata), **Phase 8** (publish queue), **Phase 9** (YouTube
publisher), **Phase 10** (scheduler) exactly as a Repurpose clip does.

---

## 10. Publishing modes (behavioural contract)

| Mode | Behaviour | Who it's for |
|---|---|---|
| `off` | Publish domain inert; clips are generated and left on disk | Default; exactly today's "create shorts" outcome |
| `manual` | Jobs can be queued and approved, but upload only when explicitly run (`POST …/run` or the CLI) | Full human control, no scheduler |
| `review` | Jobs are generated and parked at `pending_review`; approval is required before upload; the scheduler may then upload approved jobs | Semi-automatic |
| `auto` | Jobs upload automatically on schedule — **but** only if `CLIPMINER_PUBLISH_REQUIRE_APPROVAL=false`; otherwise it behaves as `review` | Unattended (opt-in, explicit) |

`CLIPMINER_PUBLISH_REQUIRE_APPROVAL=true` (the default) means **auto mode
is opt-in twice** — you must both set `mode=auto` *and* turn approval off.
This is deliberate: it is the one setting that can put content in front of
real children without a human look.

---

## 11. Risks specific to this workflow

1. **Children's-privacy enforcement** — mislabeling Made-for-Kids or
   publishing unsuitable content to a kids audience is a legal/compliance
   problem, not a bug. Mitigation: mandatory gate (Phase 6), `private`
   default privacy, approval-required default, explicit age-range targeting.
2. **Quota exhaustion mid-batch** — Mitigation: `PublishJob` records the
   quota failure distinctly and reschedules; the daily cap is enforced at
   the queue, not discovered at upload.
3. **Inauthentic-content demotion** — repetitive templated output risks
   reach/monetization. Mitigation: review-by-default, metadata variation,
   and treating "one template × hundreds" as a product anti-pattern.
4. **Non-determinism in metadata/safety LLM calls** — same handling as
   Phase 3: temperature 0 by default, assert on properties, record the
   provider/model/prompt version used on each artifact.
5. **Cropping cuts off the subject** — same as `architecture.md` risk #7;
   conservative default crop first.
6. **Secret leakage** — Mitigation: secrets via env only; DB stores a
   `credential_ref`, never the value; a test asserts no secret appears in
   logs or `PublishJob` rows.
7. **Rights** — unchanged from Phase 1: only content the operator owns or
   is authorized to repurpose; `rights_confirmed` remains enforced.

---

## 12. Open questions (need answers before the relevant phase)

1. **Age range** — which single audience bucket is the product targeting
   first (e.g. preschool 3–5, or 6–8)? This drives `CLIPMINER_AGE_TARGET`
   and the safety rule set. (Blocks Phase 6.)
2. **Caption style** — burned-in "karaoke-style" word highlight vs plain
   sentence blocks for a kids audience? (Blocks Phase 5.)
3. **Cut precision** — is frame-accurate re-encode acceptable given the
   extra render time, or is keyframe stream-copy good enough? (Blocks
   Phase 4.)
4. **Thumbnails** — extract a frame, or generate one? (Blocks Phase 7.)
5. **Publishing target** — confirm the exact Google Cloud project and
   channel, and get the current `videos.insert` daily bucket number for
   that project. (Blocks Phase 9.)
6. **AI-disclosure API support** — verify whether the current
   `videos.insert` request body exposes a disclosure field, or whether it
   must be set in Studio after upload. (Blocks Phase 9.)
7. **Scheduling cadence** — how often, and at which local times, should
   `auto` mode upload? (Blocks Phase 10.)

### Autonomous-path questions

8. **Visual provider** — which approach for scene visuals: generated images,
   generated video, selected license-clear stock, or a mix? Which vendor(s)
   behind `VisualProvider`? (Blocks Phase A4.)
9. **TTS provider/voice** — which `TTSProvider` and which voice; any specific
   timbre/pace required for a kids audience? (Blocks A5.)
10. **Background music** — license-clear library vs generated; where does it
    come from? (Blocks A5.)
11. **Autonomous scope limits** — maximum length / scene count per Short, and
    should series/multi-part topics be supported? (Blocks A1/A6.)
12. **Series & variation** — to stay within the inauthentic-content policy
    (Section 2.4), how much must consecutive autonomous Shorts differ (topic,
    structure, look)? (Blocks A1, and the `auto`-mode decision.)

---

## Next Step

This document is a **design proposal**, not an approved implementation
plan. Per the project's Rule 10 / "no implementation without approval"
convention, no implementation begins until this revised design is approved
and the blocking open questions (Section 12) are answered. **No Phase 1–3
code is modified by any part of this plan.**

**Primary-goal statement (the autonomous path):** give ClipMiner Studio a
topic → it automatically creates a kids-friendly Short → validates it →
renders it → and, when auto mode is enabled, publishes it to the configured
YouTube channel.

Recommended sequencing (design intent, not yet approved):

1. Build the **shared spine** first — kids-safety validation, render,
   metadata, publish queue (`off`/`manual`/`review`), then the YouTube
   publisher for `auto` — because it is path-agnostic and carries the
   compliance/quota risk that must be solved once.
2. Then build the **Autonomous path (A1–A6)** — the primary product goal —
   starting with `A1` (content planning) and `A2` (script), which need no
   visual/TTS vendor decisions.
3. Repurpose Mode's downstream (Phases 4–5) can be built in parallel or
   after, since it reuses the spine.

The very first concrete step recommended is the shared spine's **kids-safety
gate + render** (Phase 6 + `[render]`), since both paths depend on it and it
has no external vendor dependency.





