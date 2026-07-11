# YouTube Summariser Backend

Cloud backend for [YouTube Automatic Summariser](https://github.com/vishwak1002/youtube-automatic-summariser): FastAPI HTTP API + background worker for channel RSS polling and Gemini summarization.

The macOS app is a client only — it talks to this API over HTTPS.

## Architecture

| Process | Command | Role |
|---------|---------|------|
| **API** | `./scripts/start-api.sh` | REST API: library, search, chat, enqueue jobs |
| **Worker** | `./scripts/start-worker.sh` | Channel RSS polling, transcript fetch, summarization, embeddings |

Both processes should share the same database (Turso recommended).

## Prerequisites

- Python 3.11+ (`uv` recommended)
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) on the **worker** host: `brew install yt-dlp` / `pip install yt-dlp`
- Gemini API key: https://aistudio.google.com/apikey
- Optional: Turso database for shared cloud storage

## Quick start (local)

```bash
cp .env.example .env
# Edit .env — set GEMINI_API_KEY=

cp config.example.yaml config.yaml
# For local single-process debug, set server.run_mode: all

./scripts/start-api.sh
# or both: YTS_RUN_MODE=all ./scripts/start-api.sh
```

Health: `curl http://127.0.0.1:8742/api/health`

## Cloud deployment (24/7)

### 1. Configure

```yaml
# config.yaml
server:
  host: "0.0.0.0"
  port: 8742
  run_mode: "api"   # on the API service

database:
  turso:
    url: "libsql://your-db-name-org.turso.io"
    # prefer TURSO_AUTH_TOKEN env var
```

Worker service: same Turso URL, `run_mode: "worker"` (or `YTS_RUN_MODE=worker`).

### 2. Run two always-on processes

**API** (public HTTPS):

```bash
./scripts/start-api.sh
```

**Worker** (private; needs yt-dlp):

```bash
./scripts/start-worker.sh
```

### 3. Point the macOS app at the API

In the app: **Settings → Cloud backend** → `https://api.yourdomain.com`

## Tests

```bash
uv venv --python 3.11 .venv
uv pip install -e ".[dev]"
uv run pytest
```

## Migrate local SQLite → Turso

```bash
export YTS_TURSO_URL=libsql://your-db-org.turso.io
export TURSO_AUTH_TOKEN=...
uv run python scripts/migrate_sqlite_to_turso.py ~/.ytsummariser/data.db
```

## Related

- macOS client + monorepo history: https://github.com/vishwak1002/youtube-automatic-summariser
