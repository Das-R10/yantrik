# Yantrik — Deployment Guide

Yantrik can be deployed either as a **hosted web application** (FastAPI serving the built React SPA) or packaged as an **Electron desktop application**.

---

## 1. Web Deployment (Single-Origin FastAPI + React)

Because `backend/main.py` automatically serves `frontend/dist` when present, a single backend service can host both the API/WebSockets and the React UI on the same origin.

### Build Frontend
```bash
cd frontend
npm install --legacy-peer-deps
npm run build
# Outputs frontend/dist/
```

### Configure Production Environment (`backend/.env`)
```env
ENVIRONMENT=production
JWT_SECRET=<64-char random hex>
ENCRYPTION_SECRET=<64-char random hex>
DB_PATH=/var/data/yantrik.db
ALLOWED_ORIGINS=https://app.yourdomain.com
FRONTEND_URL=https://app.yourdomain.com
ALLOW_WEB_TERMINAL=false
```

> **Fail-Safe Production Checks:** When `ENVIRONMENT=production` (or `ALLOWED_ORIGINS` includes a non-localhost domain), `backend/core/config.py` refuses to start if `JWT_SECRET` or `ENCRYPTION_SECRET` is missing, shorter than 32 characters, or a placeholder, or if `ALLOWED_ORIGINS` contains `*`.

> **CRITICAL:** Never set `ALLOW_WEB_TERMINAL=true` on a public multi-tenant server. Web terminal executes shell commands on the host machine. Keep it `false` in production and direct users to Yantrik Desktop for terminal access.

### Initialize Database & Run
```bash
cd backend
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python migrate.py
uvicorn main:app --host 0.0.0.0 --port 8000 --workers 1
```

> **Important (`--workers 1`):** WebSocket rooms (`ConnectionManager.rooms` in `backend/routers/chat.py`) and SQLite (`hive.db`) are stored in-process/single-file. Running multiple Uvicorn workers without an external pub/sub broker (e.g., Redis) will split WebSocket rooms across processes. Use `--workers 1` or attach a persistent volume for `DB_PATH`.

### Reverse Proxy (Nginx / Caddy / Railway / Render)
- Enable **WebSocket upgrade headers** (`Upgrade` and `Connection: upgrade`) for `/api/chat/ws/*`.
- Enforce **HTTPS / WSS** in production so JWTs and API keys are encrypted in transit.
- Mount a **persistent disk** for `DB_PATH` (containers without persistent storage will lose `hive.db` on redeploy).

---

## 2. Desktop Packaging (Electron)

`electron-builder.json` packages:
- `electron/**/*` and `frontend/dist/**/*` into `app.asar` (with `node-pty` unpacked).
- `backend/` source files (`*.py`, `requirements.txt`, `.env.example`, excluding `venv/`, `.env`, `*.db`) into `resources/backend/`.
- `frontend/dist/` into `resources/frontend/dist/` so the spawned FastAPI backend can serve the SPA in packaged mode.

### Build Unpacked Directory (Windows)
```bash
npm install
npm run build:frontend
npm run pack
# Output: dist-electron/win-unpacked/Yantrik.exe
```

### Build Installer
```bash
npm run build
# Windows: dist-electron/Yantrik Setup 1.0.0.exe (NSIS)
```

### Packaged Runtime Requirements & Next Steps for Distribution
1. **Python Runtime**: Packaged builds currently fall back to system `python` unless a frozen Python executable or embedded Python runtime is placed in `resources/python/` (see `ELECTRON_SETUP.md` for PyInstaller instructions).
2. **macOS Icon & Cross-Platform Native Builds**: `public/logo.ico` (Windows), `public/logo.png` (Linux), and `public/logo.icns` (macOS) are all present in `public/`. Because `electron-builder.json` sets `"npmRebuild": false`, run `npm install` on the target OS before packaging so `node-pty` compiles for that platform (macOS DMG/ZIP builds must be run on macOS).
3. **Code Signing**: Windows NSIS and macOS DMG installers require code-signing certificates to avoid OS SmartScreen/Gatekeeper warnings.
