# Yantrik

**Yantrik** is a collaborative AI-powered coding environment combining a shared Monaco code editor, real-time WebSocket team chat, an autonomous multi-provider tool-calling coding agent (**Agent Mode** & **Ask Mode**), an integrated desktop PTY terminal (`node-pty` + `xterm.js`), Open Forum public workspaces, and Hackathon team management.

---

## Architecture Overview

Yantrik is structured as a three-tier monorepo:

| Layer | Directory | Technology Stack | Port |
|-------|-----------|------------------|------|
| **Backend API & WebSockets** | `backend/` | FastAPI, Uvicorn, aiosqlite (SQLite), PyJWT, bcrypt, Fernet (`cryptography`) | `8000` |
| **Web Frontend** | `frontend/` | React 18, TypeScript, Vite 5, Monaco Editor, Zustand, React Query, xterm.js | `3000` (dev) |
| **Desktop Shell** | `electron/` | Electron 31, `node-pty`, `chokidar` bidirectional file sync, `electron-builder` | — |

### Key Directories

- `backend/main.py` — FastAPI application entrypoint, CORS, security headers, rate limiting (`slowapi`), and static frontend serving.
- `backend/core/` — Database schema (`database.py`), configuration validation (`config.py`), JWT auth (`auth.py`), Fernet encryption (`encryption.py`), multi-provider LLM & tool router (`llm.py`), model registry (`models.py`), diff engine (`diff_engine.py`), safety classifier & controlled runner (`agent_safety.py`), 11 workspace tools (`agent_tools.py`), and autonomous tool-calling loop (`agent_executor.py`).
- `backend/routers/` — Feature routers mounted under `/api`: `auth`, `projects`, `files`, `chat` (WebSocket + autonomous event streaming), `billing` (API key vault + status), `forum`, `friends`, `hackathon`.
- `backend/migrate.py` — Idempotent SQLite schema initializer and migrator.
- `frontend/src/pages/` — Landing, Auth, Dashboard, Project IDE, Profile/API Keys, Open Forum, Public Project, Hackathon, How-To-Use, and 404 pages.
- `frontend/src/components/` — `FileTree`, `Terminal`, `DiffViewer`, `AgentActivityPanel`, `AgentSteps`, `ResizeHandle`, and `ui/` primitives.
- `electron/` — Desktop main process (`main.js`), context-isolated IPC bridge (`preload.js`), local workspace watcher (`file-sync.js`), and splash screen (`loading.html`).

---

## Supported LLM Providers (BYOK + Local)

Yantrik stores zero server-side LLM API keys by default. Each user encrypts and stores their own keys (AES-128-CBC + HMAC-SHA256 via Fernet) in **Profile → API Keys**:

- **Groq** (`llama-3.3-70b-versatile`, `llama-3.1-8b-instant`, `mixtral-8x7b-32768`, `gemma2-9b-it`, live model discovery)
- **OpenAI** (`gpt-4o`, `gpt-4o-mini`, `gpt-4-turbo`, live model discovery)
- **Anthropic** (`claude-opus-4-6`, `claude-sonnet-4-6`, `claude-haiku-4-5-20251001`)
- **Google Gemini** (`gemini-1.5-pro`, `gemini-1.5-flash`, `gemini-2.0-flash`)
- **Ollama** (local models at configurable `http://localhost:11434` URL, live `/api/tags` discovery)

---

## Quick Start

See **[SETUP.md](./SETUP.md)** for full step-by-step instructions.

```bash
# 1. Backend
cd backend
python -m venv venv
venv\Scripts\activate          # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python migrate.py
python run.py

# 2. Frontend (Web)
cd frontend
npm install --legacy-peer-deps
cp .env.example .env
npm run dev

# 3. Desktop App (Electron, from repo root)
npm install
npm run dev
```

---

## Documentation Index

- **[SETUP.md](./SETUP.md)** — Local development setup, testing, and Electron desktop instructions.
- **[docs/ENV_REFERENCE.md](./docs/ENV_REFERENCE.md)** — Complete backend and frontend environment variable reference.
- **[docs/FEATURE_CHECKLIST.md](./docs/FEATURE_CHECKLIST.md)** — Verified status of every feature and user workflow.
- **[docs/DEPLOYMENT.md](./docs/DEPLOYMENT.md)** — Production web deployment and desktop packaging guide.
- **[docs/KNOWN_LIMITATIONS.md](./docs/KNOWN_LIMITATIONS.md)** — Current architectural constraints, disabled/stubbed subsystems, and prerequisites.
- **[SECURITY.md](./SECURITY.md)** — Security architecture and production hardening checklist.
- **[ELECTRON_SETUP.md](./ELECTRON_SETUP.md)** — Electron IPC and `node-pty` architecture details.
- **[SUPABASE_SETUP.md](./SUPABASE_SETUP.md)** — Optional Supabase email-confirmation/password-reset integration guide.
- **[LICENSE](./LICENSE)** — Proprietary acquisition ownership notice draft and third-party dependency notice.

---

## Ownership & Third-Party Dependencies

Original Yantrik source code is governed by the draft notice in **[LICENSE](./LICENSE)** (prepared for exclusive IP transfer on ExitBid). All third-party open-source packages remain the property of their respective authors under their upstream licenses:
- **Backend (Python)**: FastAPI (MIT), Uvicorn (BSD-3), aiosqlite (MIT), PyJWT (MIT), bcrypt (Apache-2.0), cryptography (Apache-2.0/BSD), Pydantic (MIT), httpx (BSD-3), slowapi (MIT), Official Groq/OpenAI/Anthropic/Google SDKs.
- **Frontend (Node/npm)**: React 18 (MIT), TypeScript (Apache-2.0), Vite (MIT), Monaco Editor (MIT), xterm.js & `@xterm/addon-fit` (MIT), Zustand (MIT), TanStack Query (MIT), Tailwind CSS (MIT), Radix UI / shadcn/ui (MIT), Lucide React (ISC), Axios (MIT), Supabase JS (MIT).
- **Desktop (Node/npm)**: Electron (MIT), `node-pty` (MIT), `chokidar` (MIT), `electron-builder` (MIT).
