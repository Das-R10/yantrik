# Yantrik — Pre-Release Security & Acquisition Readiness Report

**Date:** 2026-12-03  
**Phase:** Phase 2 — Repository Security & Acquisition Preparation  
**Status:** Preparation complete; **no commits, pushes, key rotations, history rewrites, or deployments performed** (awaiting explicit approval).

---

## 1. All Changes Made (Phase 2)

### 1.1 `.gitignore` Hardening
Updated [`.gitignore`](./.gitignore) to exclude:
- **AI / Local Assistant Settings:** `.claude/`, `*.local.json`
- **Virtual Environments:** `.venv/` (alongside existing `venv/`, `env/`, `ENV/`)
- **Environment Files:** `.env`, `.env.*` while explicitly preserving `!.env.example` (`backend/.env.example`, `frontend/.env.example`)
- **Private Keys & Credentials:** `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*credentials*.json`, `*service-account*.json`, `firebase-credentials.json`
- **SQLite Sidecars & Databases:** `*.db-wal`, `*.db-shm`, `*.sqlite-wal`, `*.sqlite-shm` (alongside `*.db`, `*.db-journal`, `*.sqlite`, `*.sqlite3`)
- **Editor / OS Artifacts:** `.vscode/`, `.idea/`, `*.swp`, `*.swo`, `*~`, `.DS_Store`, `Thumbs.db`, `*.suo`, `*.ntvs*`, `*.njsproj`, `*.sln`, `*.local`
- Preserved `/lib/` and `/lib64/` root-anchored rules so `frontend/src/lib/` remains unignored.

### 1.2 Untracked Local IDE/Agent Files
- Executed `git rm --cached .claude/settings.local.json backend/.claude/settings.local.json`.
- Both files are removed from the Git index (staged `D` in index only) while **preserved intact on local disk** and now ignored by `.gitignore` (`.claude/` and `*.local.json`) so they cannot be re-added accidentally.

### 1.3 Documentation Corrections & Consistency Updates
- **[`CLAUDE.md`](./CLAUDE.md):** Replaced outdated `final-project/` directory references, Firebase Google Sign-In instructions, `FIREBASE_CREDENTIALS_PATH`, `VITE_FIREBASE_*`, `DATABASE_URL`, and `/pricing` route notes with the actual repository layout, dual-mode authentication (built-in local JWT + optional Supabase Auth), `DB_PATH`, `ALLOW_WEB_TERMINAL`, `frontend/src/lib/` modules, and current test/build commands.
- **[`SUPABASE_SETUP.md`](./SUPABASE_SETUP.md):** Removed unimplemented Google OAuth references (current `AuthPage.tsx` + `supabase.ts` implement email/password signup, email confirmation, login, and password reset), removed unused backend `SUPABASE_ANON_KEY` line, replaced `cd final-project` with repository root instructions, and removed stale Firebase migration troubleshooting.
- **[`SECURITY.md`](./SECURITY.md):** Corrected the security headers section to match `backend/main.py` (`SecurityHeadersMiddleware` sets `X-Content-Type-Options`, `X-Frame-Options`, `X-XSS-Protection`, `Referrer-Policy`; `Content-Security-Policy` is not currently set by middleware and should be configured at the reverse proxy if needed). Updated production checklist and changelog to include `ALLOW_WEB_TERMINAL=false` and path/sandbox hardening.
- **[`ELECTRON_SETUP.md`](./ELECTRON_SETUP.md):** Replaced deprecated `Python 2.7` / `windows-build-tools` instructions with Visual Studio Build Tools (C++ workload) + Python 3.x.
- **[`frontend/README.md`](./frontend/README.md):** Replaced placeholder `# Welcome to  project` stub with concise pointer to root `README.md` and `SETUP.md`.
- **[`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md) & [`docs/KNOWN_LIMITATIONS.md`](./docs/KNOWN_LIMITATIONS.md):** Updated macOS icon notes to reflect that `public/logo.icns` has now been generated and verified.

### 1.4 Electron Packaging & macOS Icon Fix
- **Created [`public/logo.icns`](./public/logo.icns):** Generated a valid multi-resolution Apple ICNS file (`16`, `32`, `64`, `128`, `256`, `512`, `1024` px PNG-backed chunks, verified via Pillow `ICNS (1024, 1024)`, 388,535 bytes) from `public/logo.png` (`1254x1254` PNG).
- **Hardened [`electron-builder.json`](./electron-builder.json):** Added defense-in-depth exclusions to `extraResources` (`!.claude/**`, `!tests/**`, `!*.db-*`, `!*.sqlite*`, `!.env.*`, `!*.pem`, `!*.key`, `!*credentials*.json`) alongside existing `!venv/**`, `!.venv/**`, `!.env`, `!*.db`, and verified `dist-electron/win-unpacked/resources/backend/` contains zero `.env`, `.db`, `venv`, `.claude`, or credential files.
- **Platform Readiness:**
  - **Windows (`nsis` x64):** `public/logo.ico` (`256x256` RGBA) valid; `node-pty` native module prebuilt in root `node_modules/`.
  - **Linux (`AppImage` / `deb` x64):** `public/logo.png` (`1254x1254` RGB) valid; `npmRebuild: false` requires running `npm install` on a Linux host prior to packaging so `node-pty` compiles for Linux.
  - **macOS (`dmg` / `zip` x64 + arm64):** `public/logo.icns` and `electron/entitlements.mac.plist` both present and valid; packaging and code-signing/notarization require a macOS host.

---

## 2. Verification Results (Re-Run After Edits)

| Check | Command | Result |
|-------|---------|--------|
| **Secret & Local Path Scan** | Python regex scan across workspace (excluding `node_modules/`, `venv/`, `.git/`, `dist-electron/`, `dist/`, `.claude/`, binary assets) | **PASS (`TOTAL_HITS: 0`)** — zero live tokens, private keys, or developer home paths found |
| **Backend API & Security Tests** | `backend\venv\Scripts\python.exe -m unittest discover -s tests -v` | **PASS (4/4 tests in 1.993s)** — `test_api_key_encryption_roundtrip`, `test_auth_validation_and_login`, `test_health_and_billing_launch`, `test_project_files_path_traversal_and_sandboxed_run` |
| **Frontend Unit & Component Tests** | `cd frontend && npm run test` (Vitest v3.2.7) | **PASS (2 test files, 4/4 tests)** — `example.test.ts`, `components.test.tsx` |
| **Frontend TypeScript Check** | `cd frontend && npx tsc --noEmit` | **PASS (exit code 0)** |
| **Git Index & Ignore Verification** | `git check-ignore -v` & `git status --ignored --short` | **PASS** — `.claude/`, `.env`, `.env.*`, `*.pem`, `*.key`, `*credentials*.json`, `*.db-wal`, `*.db-shm` ignored; `*.env.example` and `frontend/src/lib/` preserved |

---

## 3. Files Excluded from Git

Verified via `git status --ignored --short`:
- **Untracked from Git index & ignored:** `.claude/settings.local.json`, `backend/.claude/settings.local.json`
- **Ignored local secrets/runtime files on disk:**
  - `backend/.env`, `frontend/.env` (both contain placeholder values only)
  - `backend/hive.db` (plus any future `*.db-wal`, `*.db-shm`, `*.db-journal`, `*.sqlite*`)
  - `backend/venv/` (plus `.venv/`, `env/`, `ENV/`)
  - `backend/__pycache__/`, `backend/core/__pycache__/`, `backend/routers/__pycache__/`, `backend/tests/__pycache__/`
  - `node_modules/`, `frontend/node_modules/`, `package-lock.json`, `frontend/package-lock.json`
  - `frontend/dist/`, `dist-electron/`
  - `.claude/`, `backend/.claude/`

---

## 4. Remaining Security Risks

1. **Exposed Supabase `service_role` Key in Existing Git Commit `b1adf74` (CRITICAL):**
   - Blob `09069a3c` (`SUPABASE_SETUP.md:64` in `initial commit` `b1adf74` on `origin/main`) still holds the previously committed 219-character `service_role` JWT.
   - Working-tree redaction is complete, **but Git history has NOT been rewritten yet** per Phase 2 constraints.
2. **Hardcoded Fallback Defaults in Backend Code (Medium/High if misconfigured in prod):**
   - `backend/core/auth.py` (`JWT_SECRET` default `"yantrik-secret-change-in-prod"`) and `backend/core/encryption.py` (`ENCRYPTION_SECRET` default `"yantrik-default-change-in-prod-please"`).
   - `backend/main.py` warns on startup but does not abort; production deployments must set strong 64-char hex secrets.
3. **No `Content-Security-Policy` Header on Backend Responses (Low/Medium):**
   - `SecurityHeadersMiddleware` sets `X-Content-Type-Options`, `X-Frame-Options`, `X-XSS-Protection`, and `Referrer-Policy`, but omits `CSP` (Monaco loads CDN assets by default). Enforce CSP at reverse proxy if needed.
4. **Code-Runner Subprocess Isolation (Low/Medium for multi-tenant web):**
   - `POST /api/projects/{id}/files/{file_id}/run` strips backend secrets (`_build_sandboxed_env()`) and runs in a temporary directory, but does not use Docker/Firecracker/seccomp isolation. Documented in `docs/KNOWN_LIMITATIONS.md`.

---

## 5. Secret History Cleanup Instructions (For Approved Execution Phase)

Perform these steps **only after verifying `yantrik.codes` production linkage** (Section 6):

### Step A: Rotate the Compromised Supabase Key
1. In the Supabase Dashboard for the project referenced in `b1adf74:SUPABASE_SETUP.md`, go to **Project Settings → API** and rotate/regenerate the `service_role` key (or delete the Supabase project if it is an unused/retired dev project).
2. If `yantrik.codes` actively uses that Supabase project, update `SUPABASE_SERVICE_KEY` in the `yantrik.codes` hosting environment immediately upon rotation.

### Step B: Produce a History-Clean Repository for ExitBid Transfer
Choose **one** of the following options depending on whether you are transferring a clean ExitBid repository or cleaning `origin`:

- **Option 1 (Recommended for ExitBid IP Handoff — Clean Orphan History / New Transfer Repo):**
  1. Stage all intended files (`git add -A`, confirming `git status` excludes `.env`, `hive.db`, `.claude/`, etc.).
  2. Create a clean orphan commit containing zero legacy history:
     ```bash
     git checkout --orphan clean-release
     git add -A
     git commit -m "Initial release: Yantrik collaborative AI coding platform"
     ```
  3. Verify `git rev-list --all --objects` and `git log --all -S "service_role"` show only the clean commit and zero leaked JWTs, then push `clean-release:main` to the dedicated ExitBid transfer repo (or replace `main` locally if approved).

- **Option 2 (Rewrite Existing Repo History with `git filter-repo`):**
  1. Create a `replacements.txt` mapping the exposed JWT string to `your-service-role-key-here`.
  2. Run `git filter-repo --replace-text replacements.txt --force`.
  3. Commit all Phase 2 working-tree changes, verify with `git log --all -S "eyJhbGci"`, and (only after pausing/confirming `yantrik.codes` auto-deploy) force-push `git push --force origin main`.
  4. Contact GitHub Support if cached commits/PR views on `Yantrik-collab-coding/Yantrik` must be purged.

---

## 6. Production Deployment Precautions (`yantrik.codes`)

- **Do NOT push or force-push to `origin/main` (`https://github.com/Yantrik-collab-coding/Yantrik.git`)** until you check GitHub Repo **Settings → Webhooks / GitHub Apps** and the `yantrik.codes` hosting dashboard to verify whether `main` triggers auto-deploy.
- **Do NOT rotate the Supabase `service_role` key** without confirming whether the live `yantrik.codes` backend depends on that exact Supabase project.
- Keep `ALLOW_WEB_TERMINAL=false` and `--workers 1` (single-process SQLite + in-memory WebSocket rooms) on any live deployment.
- Keep `JWT_SECRET`, `ENCRYPTION_SECRET`, and `ALLOWED_ORIGINS` set explicitly on the production server.

---

## 7. Remaining Limitations

1. **Git History Still Contains `b1adf74` (`SUPABASE_SETUP.md` JWT):** Intentionally untouched in Phase 2 until approval.
2. **Uncommitted Working Tree:** All 31 modified files, 2 index removals (`.claude/settings.local.json`), and 13 untracked files (including `frontend/src/lib/`, `docs/`, `README.md`, `public/logo.icns`, tests, and reports) remain uncommitted locally as instructed.
3. **Misleading / Legacy UI Copy in Unmodified Pages (Transparently Documented):**
   - `frontend/src/pages/LandingPage.tsx` still lists a `"Git Integration"` feature card (`Built-in version control with branch management and conflict resolution`), which is not implemented (disclosed in `docs/FEATURE_CHECKLIST.md` #22 and `docs/KNOWN_LIMITATIONS.md` §1).
   - `frontend/src/pages/HowToUsePage.tsx` still contains the legacy heading `"How to use Hive"` and `"After payment, go to Profile → API Keys"` text.
4. **Disabled Billing & Unused Frontend Packages:**
   - Payment gateways (`Stripe` / `Razorpay`) are disabled (`gateway: "none"`, `PricingPage.tsx` commented out).
   - `firebase` (`^10.12.0`) and `diff2html` remain in `frontend/package.json` unused; `google-generativeai` in `backend/requirements.txt` is deprecated in favor of `google-genai`.
   - `npm run lint` in `frontend/` still reports pre-existing ESLint issues (noted in `docs/KNOWN_LIMITATIONS.md`).
5. **No `LICENSE` File at Repository Root:** Add a proprietary/transfer `LICENSE` or acquisition notice if required by ExitBid.
6. **Electron Packaging Caveats:**
   - Packaged desktop apps fall back to system `python` unless an embedded Python runtime / PyInstaller binary is placed in `resources/python/`.
   - Windows/macOS installers are unsigned (no code-signing certificate configured).
   - Linux (`AppImage`/`deb`) and macOS (`dmg`/`zip`) builds must be executed on Linux/macOS hosts respectively so `node-pty` compiles for the target OS.
