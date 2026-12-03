# Yantrik — Known Limitations & Technical Debt

This document provides a transparent summary of current limitations and areas an acquirer should understand prior to production launch.

## 1. Disabled / Unimplemented Features
- **Payment & Subscription Gateways (`backend/routers/billing.py`)**: Razorpay and Stripe checkout, verification, webhook, and cancellation endpoints are disabled. `GET /api/billing/status` returns `gateway: "none"` with all model tiers (`free`, `byok`, `ollama`) unlocked, and `routers/files.py` `_get_user_tier()` returns `"ollama"` for all users. `PricingPage.tsx` is commented out in `frontend/src/App.tsx`.
- **Git Integration (Unimplemented)**: Built-in Git branch management and conflict resolution are not implemented (the earlier landing-page card advertising Git integration has been removed; file version history and AI diff review are implemented instead).

## 2. Scalability & Architecture Constraints
- **SQLite Database**: Persistence uses `aiosqlite` with raw SQL queries against a single local SQLite file (`hive.db`). While `SETUP.md` previously suggested swapping `DATABASE_URL` to PostgreSQL, `core/database.py` and all routers use `aiosqlite.connect(DB_PATH)` directly with SQLite syntax (`INSERT OR IGNORE`, `?` placeholders). Migrating to PostgreSQL requires rewriting database access to `asyncpg` or SQLAlchemy.
- **In-Memory WebSocket Rooms**: `ConnectionManager` in `backend/routers/chat.py` holds room connections in Python process memory. Horizontal scaling across multiple backend instances requires adding a Redis pub/sub layer.
- **No Live CRDT / Co-Editing in Monaco**: Real-time collaboration covers team chat, AI agent job streaming, diff accept/reject broadcasts, and file tree reloads. Simultaneous character-by-character cursor/document co-editing (e.g., Yjs/CRDT) in Monaco is not implemented.

## 3. Execution & Security Considerations
- **Code Runner & Agent Command Sandboxing**: `POST /api/projects/{id}/files/{file_id}/run` and agent `run_command`/`run_tests` run in an isolated temporary directory with backend secrets stripped (`build_sandboxed_env()`). On untrusted public multi-tenant deployments (`ENVIRONMENT=production`), set `SANDBOX_RUNNER=docker` so commands execute inside ephemeral `--network=none` containers rather than host subprocesses (or direct users to Yantrik Desktop).
- **Web Terminal (`POST /api/projects/{id}/terminal`)**: Disabled by default (`ALLOW_WEB_TERMINAL=false`) because it executes shell commands on the backend host. Full interactive terminal functionality is intended for the Electron desktop app (`node-pty`).
- **Monaco CDN Loader**: `@monaco-editor/react` defaults to loading Monaco assets from jsDelivr CDN unless configured with a local loader. Fully air-gapped environments would need local Monaco worker bundling.
- **Google Gemini SDK Deprecation**: `backend/requirements.txt` uses `google-generativeai>=0.7.0`, which Google has deprecated in favor of `google-genai`.

## 4. Desktop Packaging & UI Notes
- **Bundled Python Not Included**: `electron/main.js` looks for `resources/python/python.exe` (or `bin/python3`) and falls back to system Python. End-users installing the desktop app need Python 3.11+ with `backend/requirements.txt` installed unless PyInstaller / embedded Python is bundled.
- **Desktop Packaging Assets & Native Modules**: `public/logo.ico`, `public/logo.png`, and `public/logo.icns` are present, and `electron-builder.json` configures Windows NSIS, macOS DMG/ZIP, and Linux AppImage/DEB targets; however, `npmRebuild` is disabled (`false`), so `node-pty` must be installed on each target OS before packaging (and installers remain unsigned until code-signing certificates are configured).
- **Unused Legacy Dependencies & Code**: `firebase` remains in `frontend/package.json`, `diff2html` is installed unused, `ChatPanel.tsx` / `ChatPanel.integration.ts` exist alongside the inline chat implementation still active in `ProjectPage.tsx`, and `npm run lint` reports 98 pre-existing ESLint errors (mostly `@typescript-eslint/no-explicit-any` and empty `catch {}` blocks in `ui/` and page components).
