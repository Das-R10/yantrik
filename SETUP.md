# Yantrik — Setup Guide

This guide covers setting up Yantrik from a fresh clone for **Web Development**, **Desktop (Electron) Development**, and **Testing**.

---

## Prerequisites

- **Python** 3.11 or 3.12+
- **Node.js** 18+ (tested with Node 24.14.0 & npm 11.9.0)
- **Windows only (for Desktop `node-pty`)**: Visual Studio Build Tools with C++ workload (required if building `node-pty` from source)
- **Optional**: [Ollama](https://ollama.com) for local LLM inference, and a [Supabase](https://supabase.com) project if you want hosted email verification / password recovery instead of built-in local JWT auth.

---

## 1. Backend Setup (FastAPI + SQLite)

```bash
cd backend
python -m venv venv

# Windows PowerShell / CMD:
venv\Scripts\activate
# macOS / Linux:
# source venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
```

Edit `backend/.env` and set strong random values for `JWT_SECRET` and `ENCRYPTION_SECRET`:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Initialize the SQLite database (`hive.db` by default):

```bash
python migrate.py
```

Start the backend server (listens on `http://localhost:8000`):

```bash
python run.py
```

Verify health:

```bash
curl http://localhost:8000/api/health
# {"status":"ok","version":"1.0.0"}
```

---

## 2. Frontend Setup (React + Vite)

```bash
cd frontend
npm install --legacy-peer-deps
cp .env.example .env
```

> **Authentication Mode:**
> - If `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` in `frontend/.env` are left as placeholders or omitted, Yantrik automatically uses **built-in local email/password auth** (`/api/auth/signup` and `/api/auth/login`).
> - If you configure real Supabase credentials in both `frontend/.env` and `backend/.env`, Yantrik uses Supabase Auth + `/api/auth/supabase`. See [SUPABASE_SETUP.md](./SUPABASE_SETUP.md).

Start the Vite dev server (listens on `http://localhost:3000` and proxies `/api` + WebSockets to `localhost:8000`):

```bash
npm run dev
```

Open `http://localhost:3000` in your browser.

---

## 3. Desktop App Setup (Electron + node-pty)

From the repository root (above `backend/` and `frontend/`):

```bash
npm install
npm run dev
```

`npm run dev` starts the Vite dev server on `:3000`, waits until it is reachable, and launches Electron (`electron/main.js`). Electron automatically locates `backend/venv` (if present) and spawns `uvicorn` on `:8000`.

> **Note:** `package.json` clears `ELECTRON_RUN_AS_NODE` via `cross-env` so launching from VS Code / Cursor / Antigravity integrated terminals works reliably.

---

## 4. Running Builds, Tests & Linting

### Backend Unit & API Security Tests
```bash
cd backend
python -m unittest discover -s tests -v
```

### Frontend Tests, Typecheck, Lint & Production Build
```bash
cd frontend
npm run test          # Vitest suite
npx tsc --noEmit      # TypeScript check
npm run lint          # ESLint
npm run build         # Outputs frontend/dist/
```

### Electron Unpacked / Installer Build
```bash
# From repository root:
npm run build:frontend
npm run pack          # Unpacked desktop build in dist-electron/win-unpacked/
npm run build         # Full installer build via electron-builder
```
