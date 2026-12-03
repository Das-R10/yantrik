# Yantrik — Feature Checklist

Statuses reflect live verification during audit & QA testing:
- **WORKING**: Verified end-to-end against running servers/UI/tests.
- **PARTIALLY WORKING**: Core path works, with caveats or incomplete integration.
- **BLOCKED BY CREDENTIALS**: Code implemented and wired, but requires external provider API keys / local Ollama / Supabase project to execute live.
- **NOT IMPLEMENTED**: Advertised or stubbed without active implementation.

| # | Feature / User Journey | Status | Notes |
|---|------------------------|--------|-------|
| 1 | Application launch & onboarding | **WORKING** | Verified in headless Chrome (`/`, `/auth`, `/how-to-use`) and Electron dev boot. |
| 2 | User registration & login (Local JWT) | **WORKING** | Verified signup, login, `/auth/me` persistence, and bcrypt + PyJWT flow in UI & API tests. |
| 2b | User registration & login (Supabase) | **BLOCKED BY CREDENTIALS** | Implemented in `lib/supabase.ts` & `/api/auth/supabase`; requires real Supabase project keys. |
| 3 | Creating a new project | **WORKING** | Verified via Dashboard modal and `POST /api/projects/` (owner role assigned). |
| 4 | Opening an existing project | **WORKING** | Verified Dashboard navigation, invite-code join (`POST /api/projects/join/{code}`), and reload. |
| 5 | Creating, editing & saving files | **WORKING** | Verified `FileTree` folders/files, Monaco Editor editing, `PUT /files/{id}`, version history, and rollback. |
| 6 | Autonomous coding agent (`Agent Mode` & `Ask Mode`) | **PARTIALLY WORKING** | 11 structured tools (`list_files`, `read_file`, `create_file`, `edit_file`, `delete_file`, `search_files`, `run_command`, `get_terminal_output`, `inspect_project`, `run_tests`, `get_file_diff`), safety tiers (Category A/B/C), cancellation, approvals, and real-time WebSocket activity verified via E2E tests (`test_autonomous_agent.py`) + live Groq tool-calling smoke check; live multi-turn runs for OpenAI/Anthropic/Gemini/Ollama require provider credentials. |
| 7 | Switching between LLM providers | **WORKING** | Verified `GET /api/projects/models`, `GET /api/projects/models/live`, Groq chat-model filtering, and `PATCH /api/projects/{id}/model`. |
| 8 | Supplying personal API keys (BYOK) | **WORKING** | Verified Fernet-encrypted storage, listing without plaintext exposure, and deletion in UI & API. |
| 9 | AI-generated code changes & self-correction | **PARTIALLY WORKING** | Live workspace create/edit + syntax error detection + self-correction + `pending_diffs` review verified in mocked E2E tests (`test_autonomous_agent.py`); live LLM multi-provider runs require provider keys. |
| 10 | Viewing code diffs | **WORKING** | Verified `DiffViewer` component rendering + `GET /api/projects/{id}/diffs`. |
| 11 | Accepting & rejecting changes | **WORKING** | Verified `POST /diffs/{diff_id}/accept` (writes file + saves version) and `/reject` via API & component tests. |
| 12 | Integrated terminal (Desktop PTY) | **PARTIALLY WORKING** | `node-pty` compiles, loads in Electron main process, and `Terminal.tsx` + `preload.js` IPC bridge are wired; full interactive PTY keystroke test inside rendered Electron window not automated headlessly. |
| 12b | Integrated terminal (Web fallback) | **PARTIALLY WORKING** | Gated behind `ALLOW_WEB_TERMINAL=true` for host safety (returns 403 when disabled); when enabled, executes commands in isolated temp dir with sanitized env. |
| 13 | Running code files (`▶ Run`) | **WORKING** | Verified Python execution in isolated temp directory with stripped secrets (`MONACO_E2E_RUN_OK`). |
| 14 | Real-time collaboration | **WORKING** | Verified multi-client WebSocket broadcast of chat messages and diff accept/reject notifications; note: Monaco editor content itself is save-and-sync, not operational-transform / CRDT live cursor co-editing. |
| 15 | WebSocket connections | **WORKING** | Verified authenticated `/api/chat/ws/{project_id}?token=...` connection, rejection of unauthorized users (4001/4003), and live status indicator. |
| 16 | Project synchronization | **PARTIALLY WORKING** | API ZIP export, `sync-file` endpoints, and Electron `chokidar` file watcher (`file-sync.js`) implemented; full desktop disk-watcher cycle not exercised headlessly. |
| 17 | User profile & settings | **WORKING** | Verified UID display, avatar color picker, API key vault, Friends by UID, and password change API. |
| 18 | Billing & subscription flows | **NOT IMPLEMENTED** | Payment routes (`/create-order`, `/verify`, `/stripe-webhook`, `/cancel`) are disabled/commented out in `routers/billing.py`; app runs in free/self-hosted mode (`gateway: "none"`). |
| 19 | Electron desktop functionality | **PARTIALLY WORKING** | Verified `electron .` startup with `backend/venv` auto-detection, backend health check, Vite loading, and `npm run pack` Windows unpacked build (`dist-electron/win-unpacked/Yantrik.exe`). NSIS installer & macOS/Linux builds not run. |
| 20 | App restart & data persistence | **WORKING** | Verified SQLite (`hive.db`) persistence across browser reloads and backend restarts. |
| 21 | Open Forum & Hackathons | **WORKING** | Verified public project feed, join request/approve flow, hackathon creation, teams, and judge overview via API + page render checks. |
| 22 | Git integration (branch/conflict management) | **NOT IMPLEMENTED** | Built-in Git branch/conflict management is not implemented; the misleading feature card was removed from `LandingPage.tsx` and replaced with the implemented Version History & Diffs workflow. |
