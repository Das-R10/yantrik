# CLAUDE.md

This file provides guidance to AI coding assistants when working with this repository.

## Project Overview

**Yantrik** is a collaborative AI coding platform for teams, available as both a hosted web app and a desktop application (Electron) with a FastAPI backend and React frontend. It supports multi-provider BYOK AI coding agents (`@agent` with Groq, OpenAI, Anthropic, Google Gemini, and local Ollama), shared Monaco editing with diff review, real-time WebSocket team chat, Open Forum public workspaces, and Hackathon management.

## Architecture

### Three-Tier Structure

```
<repo-root>/
├── backend/          # FastAPI Python backend (port 8000)
│   ├── main.py       # Entry point with all routers mounted under /api
│   ├── core/         # Database, config, JWT auth, Fernet encryption, LLM/tool router, safety, 11 tools, agent loop
│   ├── routers/      # auth, projects, chat, files, billing, forum, friends, hackathon
│   └── tests/        # Backend API, security & autonomous agent E2E tests (unittest)
├── frontend/         # React + TypeScript + Vite (port 3000)
│   ├── src/pages/    # Route components
│   ├── src/components/ui/  # shadcn/ui components (plus AgentActivityPanel, AgentSteps, DiffViewer, Terminal, FileTree)
│   ├── src/lib/      # API client (api.ts), Zustand store (store.ts), Supabase client (supabase.ts), utils
│   └── src/test/     # Vitest unit & component tests
└── electron/         # Desktop shell with PTY & disk sync support
    ├── main.js       # Spawns FastAPI (prefers backend/venv), manages window, PTY sessions
    ├── preload.js    # Exposes window.electronAPI for terminal & file-sync IPC
    └── file-sync.js  # Chokidar bidirectional local workspace sync
```

### Key Technical Decisions

- **Database**: SQLite via `aiosqlite` (async). Schema initialized in `backend/core/database.py` and `backend/migrate.py`.
- **Auth**: Dual-mode authentication:
  - **Built-in local auth** (default when Supabase env vars are unset/placeholders): `/api/auth/signup` and `/api/auth/login` using bcrypt + PyJWT (`HS256`), with tokens persisted in `localStorage`.
  - **Optional Supabase Auth**: Frontend uses `@supabase/supabase-js` (`frontend/src/lib/supabase.ts`), and backend verifies Supabase tokens against `SUPABASE_URL/auth/v1/user` via `/api/auth/supabase`.
- **State Management**: Zustand (`useAuthStore`) for auth; TanStack React Query for server state.
- **Styling**: Tailwind CSS + shadcn/ui components + CSS variables (`[data-theme="light"]` / dark default).
- **Terminal**: `node-pty` in Electron for real PTY; web fallback (`/api/projects/{id}/terminal`) is disabled by default (`ALLOW_WEB_TERMINAL=false`).
- **LLM Routing**: `backend/core/llm.py` routes per-user BYOK encrypted keys (stored in `user_api_keys` via Fernet) or local Ollama (`http://localhost:11434`).

## Development Commands

All commands below assume you start from the repository root (`<repo-root>/`).

### Setup (First Time)

```bash
# Backend
cd backend
python -m venv venv
venv\Scripts\activate                  # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit backend/.env with strong JWT_SECRET and ENCRYPTION_SECRET (plus optional SUPABASE_* keys)
python migrate.py

# Frontend
cd ../frontend
npm install --legacy-peer-deps
cp .env.example .env
# Optionally edit frontend/.env with VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY
```

### Development

```bash
# Option 1: Web only (backend + frontend)
cd backend && python run.py            # Terminal 1 (http://localhost:8000)
cd frontend && npm run dev             # Terminal 2 (http://localhost:3000)

# Option 2: Desktop app (Electron + backend + frontend)
npm install                            # Root package.json (once)
npm run dev                            # Starts Vite + Electron (which spawns FastAPI)
```

### Building

```bash
# Production build (Electron app)
npm run build                          # Builds frontend, then packages Electron into dist-electron/
npm run pack                           # Unpacked Electron directory build (--dir)

# Build just frontend
cd frontend && npm run build           # Outputs frontend/dist/
```

### Testing & Linting

```bash
# Backend API & security tests
cd backend
python -m unittest discover -s tests -v

# Frontend tests, typecheck & lint
cd frontend
npm run test                           # Run Vitest tests once
npm run test:watch                     # Run tests in watch mode
npx tsc --noEmit                       # TypeScript check
npm run lint                           # ESLint
```

### Running Single Frontend Tests

```bash
cd frontend
npx vitest run src/test/components.test.tsx
npx vitest run --reporter=verbose
```

## Environment Variables

See `docs/ENV_REFERENCE.md` for the full reference. Key variables:

### Backend (`backend/.env`)

| Variable | Required | Description |
|----------|----------|-------------|
| `JWT_SECRET` | Yes (Prod) | Long random hex string for signing Yantrik JWTs |
| `ENCRYPTION_SECRET` | Yes (Prod) | Long random hex string for Fernet encryption of user API keys |
| `DB_PATH` | Optional | SQLite database file path (defaults to `hive.db`) |
| `ALLOWED_ORIGINS` | Yes (Prod) | Comma-separated CORS origins |
| `FRONTEND_URL` | Optional | Frontend URL (defaults to `http://localhost:3000`) |
| `ALLOW_WEB_TERMINAL` | Optional | Must stay `false` in multi-tenant production |
| `SUPABASE_URL` | Optional | Supabase project URL (enables `/api/auth/supabase`) |
| `SUPABASE_SERVICE_KEY` | Optional | Supabase `service_role` key (server-side verification only) |

### Frontend (`frontend/.env`)

| Variable | Required | Description |
|----------|----------|-------------|
| `VITE_SUPABASE_URL` | Optional | Supabase project URL (when omitted/placeholder, local JWT auth is used) |
| `VITE_SUPABASE_ANON_KEY` | Optional | Supabase public `anon` key paired with `VITE_SUPABASE_URL` |

## Code Patterns

### Adding API Endpoints

Backend routes are organized by feature in `backend/routers/`. All routers are mounted in `backend/main.py` with `/api` prefix:

```python
app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
```

Frontend API calls use `frontend/src/lib/api.ts` (axios instance with `/api` baseURL and auth header):

```typescript
import api from '@/lib/api'
const response = await api.get('/projects')
```

### Database Queries

Use the `get_db()` async context manager from `core.database`:

```python
from core.database import get_db

async def get_user(user_id: str):
    async for db in get_db():
        row = await db.execute("SELECT * FROM users WHERE id = ?", (user_id,))
        return await row.fetchone()
```

### Authentication

- Backend: JWT middleware in `backend/core/auth.py`, apply with `Depends(get_current_user)`
- Frontend: Token stored in `localStorage` (`yantrik_token`) via `useAuthStore` (`frontend/src/lib/store.ts`); automatically attached to API calls

### Terminal (Electron)

`frontend/src/components/Terminal.tsx` auto-detects Electron and uses real PTY via IPC:

```typescript
if (window.electronAPI?.isDesktop) {
  // Real PTY via node-pty
  window.electronAPI.ptyCreate(projectId, cwd)
  window.electronAPI.onPtyData(projectId, (data) => term.write(data))
} else {
  // Browser: run-output panel + optional gated web terminal fallback
}
```

## Important File Locations

| Purpose | Path |
|---------|------|
| Main backend entry | `backend/main.py` |
| Database schema | `backend/core/database.py` |
| LLM provider routing | `backend/core/llm.py` |
| Agent execution | `backend/core/agent_executor.py` |
| Frontend entry | `frontend/src/main.tsx` |
| Auth store | `frontend/src/lib/store.ts` |
| API client | `frontend/src/lib/api.ts` |
| Supabase client | `frontend/src/lib/supabase.ts` |
| Electron main | `electron/main.js` |
| Terminal component | `frontend/src/components/Terminal.tsx` |

## Router Structure (Frontend)

Defined in `frontend/src/App.tsx`:
- `/` — Landing page
- `/auth` — Login / signup / password reset (Supabase or local auth)
- `/dashboard` — Project list (protected)
- `/project/:id` — IDE with code editor, chat, terminal (protected)
- `/profile` — User settings, UID, friends, encrypted API keys (protected)
- `/forum` & `/forum/:id` — Public project sharing
- `/how-to-use` — Usage guide
- `/hackathon` & `/hackathon/:id` — Hackathon listings & detail
- `*` — 404 NotFound page
- (`/pricing` is currently commented out while billing is disabled)

## Common Issues

- **Windows `node-pty` build failures**: Install Visual Studio Build Tools with the C++ desktop development workload and Python 3.x.
- **Backend not starting in Electron**: Ensure `backend/venv` exists with `requirements.txt` installed, or `python` on `PATH` has them.
- **Blank terminal in Electron**: Ensure `import 'xterm/css/xterm.css'` remains in `frontend/src/main.tsx`.
- **CORS / Proxy errors**: Frontend Vite dev server proxies `/api` (HTTP + WS) to `http://localhost:8000` (see `frontend/vite.config.ts`).
