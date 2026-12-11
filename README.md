# ClipMiner (working name)

AI-powered video repurposing platform — identifies high-potential short-form
moments in long-form video and turns them into ready-to-review vertical
clips.

This repository is being built phase by phase. **Phase 1 (Video Ingestion)
is implemented.** See `docs/architecture.md` for the full system design and
`docs/phase-log.md` for what has shipped and what's next.

## Current capability (Phase 1)

- Accept a local video upload (`.mp4`, `.mov`, `.mkv`, `.webm`) or a YouTube
  URL.
- Validate the input (format, size, readability, rights confirmation for
  YouTube).
- Download (YouTube) or store (upload) the video locally.
- Extract metadata via ffprobe: duration, resolution, fps, codec, audio
  presence, file size.
- Persist a normalized `VideoAsset` record.
- Expose this over a small FastAPI service.

Transcription, candidate detection, scoring, clip generation, and everything
after it are **not yet implemented** — see `docs/architecture.md` Section 5
for the phase plan.

## Requirements

- Python 3.11+ (developed against 3.12)
- FFmpeg + ffprobe installed and on `PATH`
- Node.js (only needed once the frontend, Phase 6, exists)

## Setup

```bash
cd backend
python3 -m venv .venv

# Windows:  .venv\Scripts\activate
# macOS/Linux:
. .venv/bin/activate

pip install -r requirements.txt
```

> Note: `faster-whisper` is listed in `requirements.txt` for Phase 2 but is
> not required or used by Phase 1. If you want a faster Phase 1 setup, you
> can skip it for now and install it when Phase 2 starts.

## Running the API server

```bash
cd backend
. .venv/bin/activate
uvicorn app.main:app --reload
```

Then visit `http://127.0.0.1:8000/docs` for interactive API docs, or:

```bash
curl http://127.0.0.1:8000/health
```

### API endpoints (Phase 1)

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/videos/upload` | Upload a local video file (multipart form, field name `file`) |
| POST | `/api/videos/youtube` | Ingest a YouTube URL (`{"url": "...", "rights_confirmed": true}`) |
| GET | `/api/videos/{video_id}` | Fetch a video asset's status and metadata |
| GET | `/health` | Liveness check |

Example:

```bash
curl -X POST http://127.0.0.1:8000/api/videos/upload \
  -F "file=@/path/to/video.mp4;type=video/mp4"

curl -X POST http://127.0.0.1:8000/api/videos/youtube \
  -H "Content-Type: application/json" \
  -d '{"url": "https://www.youtube.com/watch?v=VIDEO_ID", "rights_confirmed": true}'
```

## Running the pipeline from the command line (no server needed)

```bash
cd backend
. .venv/bin/activate
python ../scripts/dev_run_pipeline.py /path/to/video.mp4
```

This runs ingestion end-to-end and prints the resulting `VideoAsset` as
JSON — useful for quickly validating the pipeline against a real file
without spinning up the API or a UI.

## Running tests

```bash
cd backend
. .venv/bin/activate
python -m pytest -v
```

33 tests currently cover: metadata extraction, upload validation, YouTube
URL validation and rights-confirmation enforcement, the ingestion
orchestration service (success and failure paths), and the API endpoints
(upload, YouTube, get-by-id, error responses).

## Configuration

All configuration is via environment variables (see
`backend/app/core/config.py`):

| Variable | Default | Purpose |
|---|---|---|
| `CLIPMINER_STORAGE_ROOT` | `storage` | Where uploaded/downloaded videos and the SQLite DB are stored |
| `CLIPMINER_DATABASE_URL` | derived from storage root | SQLAlchemy DB URL; set explicitly to use Postgres later |
| `CLIPMINER_MAX_UPLOAD_MB` | `2048` | Max upload size in MB |
| `CLIPMINER_MAX_DURATION_SECONDS` | `0` (no limit) | Optional hard cap on source video duration |
| `CLIPMINER_YOUTUBE_ENABLED` | `true` | Kill switch for YouTube ingestion |
| `CLIPMINER_REQUIRE_RIGHTS_CONFIRMATION` | `true` | Require explicit rights confirmation for YouTube ingestion |
| `CLIPMINER_FFMPEG_BIN` / `CLIPMINER_FFPROBE_BIN` | `ffmpeg` / `ffprobe` | Override binary paths if not on `PATH` |
| `CLIPMINER_LLM_PROVIDER` / `CLIPMINER_LLM_API_KEY` | unset | Reserved for Phase 3 (candidate detection/scoring); unused in Phase 1 |

Copy `.env.example` to `.env` and adjust as needed (loading it is up to your
process manager / shell — no `.env` auto-loading is wired in yet since it
isn't needed until there are more variables worth managing that way).

## Project structure

See `docs/architecture.md` Section 3 for the full annotated folder
structure and the reasoning behind it.

## Important note on content rights

This tool is intended for content you own or have explicit permission to
repurpose. YouTube ingestion requires an explicit rights confirmation and
never attempts to bypass DRM, authentication, or platform access controls.
See `docs/architecture.md` Section 8 (risk #8) and the master project
instruction, Section 15.
