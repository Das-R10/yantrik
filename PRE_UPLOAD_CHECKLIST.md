# Yantrik — Pre-Upload & ExitBid Acquisition Checklist

**Audit Date:** 2026-12-03  
**Mode:** Read-only preparation & audit (no commits, pushes, key rotations, deployments, or file deletions performed)  
**Target:** One-time complete source-code and IP acquisition on ExitBid

---

## 1. Current Project Status

| Check | Result | Details |
|-------|--------|---------|
| **Git Root** | Verified | `C:/Users/ASUS/Downloads/modified_files/Yantrik-main/Yantrik` |
| **Remote (`origin`)** | Configured | `https://github.com/Yantrik-collab-coding/Yantrik.git` (fetch & push) |
| **Current Branch** | `main` | Tracking `origin/main` at `b1adf74` (`initial commit`), 1 commit total in history |
| **Working Tree** | Dirty (unstaged) | **26** modified tracked files, **11** untracked files, **0** deleted files, **0** staged changes |
| **`frontend/src/lib` Status** | **Not ignored, NOT yet tracked** | `.gitignore` updated (`lib/` → `/lib/`), so `frontend/src/lib/` is no longer ignored, but all 4 files (`api.ts`, `store.ts`, `supabase.ts`, `utils.ts`) are still untracked (`??`) and absent from `b1adf74`. **Must be committed before push.** |
| **Core Documentation** | Present (mostly uncommitted) | `README.md` (untracked), `SETUP.md` (modified), `docs/DEPLOYMENT.md` (untracked), `docs/ENV_REFERENCE.md` (untracked), `docs/FEATURE_CHECKLIST.md` (untracked), `docs/KNOWN_LIMITATIONS.md` (untracked), plus `SECURITY.md`, `SUPABASE_SETUP.md` (modified), `ELECTRON_SETUP.md`, `CLAUDE.md` |
| **Previous Audit Fixes** | Present in working tree | Security, path-traversal, sandboxed execution, Supabase key redaction, `.gitignore`, auth fallback, React hook order, Electron `venv`/process fixes, and regression test suites are all present locally (uncommitted). |

> **Note:** Automated test suites (`python -m unittest discover -s tests -v`, `npm run test`, `npm run build`, `npm run lint`) were **not** executed during this read-only inspection. Re-run and record passing results before final handoff.

---

## 2. Files Changed

### Modified Tracked Files (26)
- `.gitignore` — Changed `lib/` and `lib64/` to `/lib/` and `/lib64/` so `frontend/src/lib/` is no longer ignored.
- `SETUP.md` — Rewritten for web, desktop (Electron), and testing setup.
- `SUPABASE_SETUP.md` — Replaced exposed Supabase `service_role` JWT and `anon` key preview with placeholders (`your-service-role-key-here`, `your-anon-key-here`).
- `backend/.env.example` — Added `ALLOW_WEB_TERMINAL=false` documentation.
- `backend/core/agent_executor.py` — Added `step_start_callback`, path traversal rejection, and `pending` / `pending_review` diff flow instead of auto-applying new files.
- `backend/main.py` — Filtered empty `ALLOWED_ORIGINS` entries, guarded `allow_credentials` when `"*"` is present, improved Supabase startup log messaging.
- `backend/requirements.txt` — Removed unused `firebase-admin` and `supabase` packages.
- `backend/routers/auth.py` — Made `verify_supabase_token` async via `httpx.AsyncClient`, removed unverified JWT decode, added `#RRGGBB` validation on avatar color and trimmed username updates.
- `backend/routers/billing.py` — Added `GET /api/billing/launch` and updated `/api/billing/status` for `SELF_HOSTED` / `gateway: "none"`.
- `backend/routers/chat.py` — Unified `execute_plan` invocation and sandboxed Python verification in `TemporaryDirectory` with `_build_sandboxed_env()`.
- `backend/routers/files.py` — Added `_sanitize_rel_path()` across file/folder/rename/sync/delete/diff-accept endpoints, `_build_sandboxed_env()` for code execution, `TemporaryDirectory` multi-file materialization in `run_file`, and gated `POST /terminal` behind `ALLOW_WEB_TERMINAL=true`.
- `backend/routers/hackathon.py` — Added missing hackathon/team existence checks and status validation (`upcoming`, `active`, `ended`).
- `backend/routers/projects.py` — Validated non-empty project name, assigned `'owner'` role on creation, and verified membership/non-empty model on `PATCH /{id}/model`.
- `electron-builder.json` — Added `frontend/dist` and `.env.example` to `extraResources`; explicitly excluded `venv/**`, `.venv/**`, `*.db`, and `.env`.
- `electron/file-sync.js` — Hardened `sanitiseName()` against `/` and leading/trailing dots.
- `electron/main.js` — Added `backend/venv` auto-detection, safer `taskkill` tree termination on Windows, `waitForBackend` settlement guard, and formatting cleanup.
- `frontend/package.json` — Added `@testing-library/dom`.
- `frontend/src/App.tsx` — Fixed `GuestRoute` redirect (`/dashboard`), `useAuthStore.getState()` usage in startup check, and added `*` catch-all `NotFound` route.
- `frontend/src/components/AgentSteps.tsx` — Counted `pending_review` steps toward completed progress.
- `frontend/src/components/Terminal.tsx` — Moved hooks unconditionally above early returns and set desktop container height to `100%`.
- `frontend/src/index.css` — Added `[data-theme="light"]` CSS variables.
- `frontend/src/pages/AuthPage.tsx` — Added local backend auth fallback (`/api/auth/signup`, `/api/auth/login`) when `!isSupabaseConfigured`, gated forgot-password UI on Supabase config, and improved error extraction.
- `frontend/src/pages/Dashboard.tsx` — Set `data-theme="light"` explicitly when toggling light mode.
- `frontend/src/pages/ProfilePage.tsx` — Updated billing UI to handle `gateway === 'none'`.
- `frontend/src/pages/ProjectPage.tsx` — Added `projectRef` and `filesRef` to avoid stale closures in unmount/file-watcher callbacks; removed dead upgrade link.
- `package.json` — Cleared `ELECTRON_RUN_AS_NODE` in `dev:electron` and pointed `pack` to `electron-builder.json`.

### New Untracked Files (11)
- `README.md`
- `backend/tests/test_api.py`
- `docs/DEPLOYMENT.md`
- `docs/ENV_REFERENCE.md`
- `docs/FEATURE_CHECKLIST.md`
- `docs/KNOWN_LIMITATIONS.md`
- `frontend/src/lib/api.ts`
- `frontend/src/lib/store.ts`
- `frontend/src/lib/supabase.ts`
- `frontend/src/lib/utils.ts`
- `frontend/src/test/components.test.tsx`

### Deleted Files (0)
- None.

### Local Ignored / Build Artifacts on Disk (Not Tracked)
- `backend/.env`, `frontend/.env` (both contain placeholder values only)
- `backend/hive.db` (176,128 bytes — local SQLite DB)
- `backend/venv/`, `backend/__pycache__/`, `node_modules/`, `frontend/node_modules/`, `frontend/dist/`, `dist-electron/`, `package-lock.json`, `frontend/package-lock.json`

---

## 3. Missing Files & Documentation Gaps

| Item | Status | Notes |
|------|--------|-------|
| `README.md` | Present (untracked) | Must be staged and committed. |
| `SETUP.md` | Present (modified) | Must be staged and committed. |
| `docs/DEPLOYMENT.md` | Present (untracked) | Must be staged and committed. |
| `docs/ENV_REFERENCE.md` | Present (untracked) | Must be staged and committed. |
| `docs/FEATURE_CHECKLIST.md` | Present (untracked) | Must be staged and committed. |
| `docs/KNOWN_LIMITATIONS.md` | Present (untracked) | Must be staged and committed. |
| `SECURITY.md` | Present (tracked) | Accurate; references `SUPABASE_SERVICE_KEY` and historical Firebase removal. |
| `SUPABASE_SETUP.md` | Present (modified) | Working copy redacted; line 120 still references `cd final-project`. |
| `ELECTRON_SETUP.md` | Present (tracked) | Accurate guide; references `final-project/` directory name from earlier structure. |
| `LICENSE` | **Missing** | No `LICENSE` file exists at repository root. Clarify IP transfer / proprietary license terms for ExitBid buyers (or include explicit transfer terms in the acquisition package). |
| `public/logo.icns` | **Missing** | Referenced by `electron-builder.json` (`mac.icon`); only `logo.ico` and `logo.png` exist in `public/`. Blocks macOS DMG packaging until generated. |
| `CLAUDE.md` | **Stale** | Tracked in root; still references `final-project/`, Firebase Google Sign-In, `FIREBASE_CREDENTIALS_PATH`, `VITE_FIREBASE_*`, and `DATABASE_URL` instead of current Supabase/local-auth + `DB_PATH` setup. |

---

## 4. Security Risks

### Current Working Tree Secret Scan
- **Live secrets in workspace files:** None detected across tracked/untracked source, config, and docs.
- **`backend/.env` and `frontend/.env`:** Verified to contain only placeholder/non-secret default values and are properly ignored by `.gitignore` and `frontend/.gitignore`.

### Remaining Security & Hygiene Risks
1. **Tracked local Claude config (`.claude/settings.local.json`, `backend/.claude/settings.local.json`):**
   - Both files are **currently tracked in Git** (`b1adf74`).
   - `.claude/settings.local.json` contains a developer-specific local Windows path (`C:\\Users\\ASUS\\Downloads\\Yantrik-main\\Yantrik-main\\frontend\\public`) and local shell permission rules (`taskkill *`, `netstat -ano`). Should be removed from Git tracking and ignored before transfer.
2. **Hardcoded Fallback Secrets in Backend Code:**
   - `backend/core/auth.py` falls back to `"yantrik-secret-change-in-prod"` when `JWT_SECRET` is unset.
   - `backend/core/encryption.py` falls back to `"yantrik-default-change-in-prod-please"` when `ENCRYPTION_SECRET` is unset.
   - `backend/main.py` logs a startup warning, but does not fail-fast in production. Buyers must ensure strong `JWT_SECRET` and `ENCRYPTION_SECRET` are set before deploying.
3. **`.gitignore` Coverage Gaps:**
   - Covered: `.env`, `.env.local`, `.env.*.local`, `*.local`, `*.db`, `*.db-journal`, `*.sqlite`, `*.sqlite3`, `firebase-credentials.json`, `venv/`, `env/`, `ENV/`, `node_modules/`, `dist-electron/`, `frontend/dist/`, `build/`, `dist/`.
   - Missing patterns: `.venv/`, SQLite WAL/SHM files (`*.db-wal`, `*.db-shm`, `*.sqlite-wal`, `*.sqlite-shm`), `.env.*` (e.g., `.env.production` with `!.env.example`), private key/certificate/credential globs (`*.pem`, `*.key`, `*.p12`, `*.pfx`, `*service-account*.json`, `*credentials*.json`), and `.claude/`.
4. **Unused Legacy Dependency (`firebase` in `frontend/package.json`):**
   - Documented in `docs/KNOWN_LIMITATIONS.md`; not a secret leak, but dead weight from removed Firebase auth.
5. **Local `backend/hive.db`:**
   - Ignored by `.gitignore`, so it will not be pushed to Git, but avoid accidentally zipping it if exporting the raw directory instead of a clean `git archive` / clone.

---

## 5. Git History Risks (CRITICAL)

- **Exposed Supabase `service_role` Key in Commit `b1adf74` (`initial commit`):**
  - Blob `09069a3c` (`SUPABASE_SETUP.md`, line 64) contains a **real 219-character Supabase `service_role` JWT** (`SUPABASE_SERVICE_KEY=eyJhbG...[REDACTED]`).
  - Because `b1adf74` is already on `origin/main` (`https://github.com/Yantrik-collab-coding/Yantrik.git`), committing the working-tree edit to `SUPABASE_SETUP.md` **will NOT remove the secret from Git history or GitHub**.
  - Anyone with read access to the repository (or an acquirer cloning history) can run `git show b1adf74:SUPABASE_SETUP.md` and extract the `service_role` key, which bypasses Supabase Row Level Security (RLS).
  - **Reflog / Stash:** `git stash list` is empty; `git reflog` only points to `b1adf74`. No other secrets were found in any of the 159 Git objects in `rev-list --all`.

---

## 6. Production Deployment Risks (`yantrik.codes`)

- **Local Workspace Findings:**
  - Zero CI/CD or hosting manifests (`Dockerfile`, `docker-compose.yml`, `Procfile`, `render.yaml`, `railway.toml`, `vercel.json`, `netlify.toml`, `fly.toml`, `CNAME`, `.github/workflows/`) exist in the repository.
  - Zero `.vercel`, `.netlify`, `.railway`, or `.render` local link directories exist.
  - Zero occurrences of `yantrik.codes` (or PaaS hostnames) exist in the codebase.
- **Remote Linkage Risk (Cannot Be Verified Offline):**
  - `origin` is `https://github.com/Yantrik-collab-coding/Yantrik.git` (`main`).
  - **If the live `yantrik.codes` deployment is connected via GitHub App / webhook auto-deploy to `Yantrik-collab-coding/Yantrik` (`main`), any push or force-push to `origin/main` will automatically trigger a production build/redeploy or disrupt the live site.**
  - **Key Rotation Coupling Risk:** If `yantrik.codes` currently uses the Supabase project whose `service_role` key was exposed in `b1adf74`, rotating that key in Supabase without first updating `SUPABASE_SERVICE_KEY` on the `yantrik.codes` host will break Supabase authentication on the live site.
  - **ExitBid IP Handoff Note:** If `yantrik.codes` is meant to remain independent or be transferred separately, confirm whether the acquirer receives a fresh clean Git repository/archive or takes over `Yantrik-collab-coding/Yantrik` after history rewrite and live deployment decoupling.

---

## 7. Exact Remaining Actions Before Publishing

Execute in order **only after explicit owner approval**:

1. **Verify Production Linkage (`yantrik.codes`):**
   - Log into the `yantrik.codes` hosting provider (and GitHub Repo Settings → Webhooks / Integrations) to confirm whether `Yantrik-collab-coding/Yantrik` (`main`) has auto-deploy enabled.
   - Pause auto-deploy on `main` (or push acquisition changes to a separate staging branch / clean transfer repository) if `yantrik.codes` must remain untouched during handoff prep.
2. **Coordinate & Rotate the Exposed Supabase `service_role` Key:**
   - Check if the Supabase project from `b1adf74:SUPABASE_SETUP.md` is still active or backing `yantrik.codes`.
   - If active: rotate/regenerate the `service_role` key in Supabase Dashboard → Project Settings → API, and immediately update `SUPABASE_SERVICE_KEY` in any live environment (`yantrik.codes`) that still relies on it (or delete the Supabase project if retired).
3. **Clean Up Tracked Local Metadata & Stale Docs (Optional but Recommended):**
   - Untrack `.claude/settings.local.json` and `backend/.claude/settings.local.json` (`git rm --cached ...`) and add `.claude/` to `.gitignore`.
   - Expand `.gitignore` with `.venv/`, `*.db-wal`, `*.db-shm`, `*.pem`, `*.key`, `*credentials*.json`.
   - Update `CLAUDE.md` (and `final-project` path references in `SUPABASE_SETUP.md` / `ELECTRON_SETUP.md`) and add a `LICENSE` file if required by ExitBid.
4. **Stage All Audit Fixes, `frontend/src/lib/`, Tests, and Acquisition Docs:**
   - Verify `git status` includes `frontend/src/lib/{api.ts,store.ts,supabase.ts,utils.ts}`, `README.md`, `SETUP.md`, `docs/{DEPLOYMENT,ENV_REFERENCE,FEATURE_CHECKLIST,KNOWN_LIMITATIONS}.md`, `backend/tests/test_api.py`, `frontend/src/test/components.test.tsx`, and all 26 modified files.
5. **Run Full Verification Suite Locally:**
   - Backend: `cd backend && venv\Scripts\python -m unittest discover -s tests -v`
   - Frontend: `cd frontend && npm run test && npx tsc --noEmit && npm run build`
   - Confirm zero secrets in working tree and clean build output.
6. **Eliminate the Exposed Secret from Git History:**
   - **Recommended for ExitBid transfer:** Create a fresh orphan initial commit (or use `git filter-repo --replace-text` / new clean repo export) containing the audited working tree so `b1adf74` and blob `09069a3c` no longer exist anywhere in history.
   - Verify with `git log --all -S "service_role"` / secret scan across `git rev-list --all --objects` that zero real tokens remain in Git history.
7. **Publish to Approved Destination:**
   - Push the verified, history-clean commit to the approved GitHub target (clean transfer repository or `origin/main` after confirming `yantrik.codes` auto-deploy status) and verify the remote clone builds cleanly from scratch.
