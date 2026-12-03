# Yantrik — Phase 12: Azure & Netlify Staging Deployment Report

**Date:** 2026-12-03  
**Deployment Status:** **PAUSED AT EXECUTION GATE — Local Preparation & Verification Complete; Live Cloud Deployment NOT Attempted**  
**Safety Compliance:** Production `yantrik.codes`, `www.yantrik.codes`, Netlify site `loquacious-kelpie-fc8ad3.netlify.app`, Azure resources, production DNS records, and Git history/remotes were **NOT** modified, restarted, pushed to, or altered.

---

## 1. Executive Summary & Reason Deployment Stopped Before Cloud Mutation

In accordance with Phase 12 safety rules:
- **Azure access is unavailable from this workstation:** `az` CLI is not installed, `Az` PowerShell modules are not installed, `%USERPROFILE%\.azure` does not exist, and `%USERPROFILE%\.ssh` contains no VM SSH key or host configuration for `yantrik-server`.
- **Netlify CLI / API access is unavailable from this workstation:** `netlify` CLI is not installed and no Netlify plugin/account is connected.
- **Staging DNS records do not exist yet:** `Resolve-DnsName` confirms neither `staging.yantrik.codes` nor `api-staging.yantrik.codes` resolves in DNS.

Therefore, per the execution rule (*"If Azure access is unavailable, STOP before attempting deployment"* and *"Before starting the VM, changing DNS, modifying reverse-proxy configuration, or creating a new cloud resource, show me the exact proposed action and wait for approval"*), **live deployment was NOT executed and no live staging URLs are claimed as verified**.

All **Phase A read-only discovery** and **Phase B / Phase D code and infrastructure preparation** have been completed and verified locally.

---

## 2. Phase A — Read-Only Azure & DNS Discovery Results

| Check | Result Observed | Details |
|-------|----------------|---------|
| `az version` / `az account show` | **Unavailable** (`az CLI not installed`) | Cannot query subscription or VM state from local machine |
| `Get-Module -ListAvailable Az*` | **Empty** | No Azure PowerShell module installed |
| `%USERPROFILE%\.azure` | **`False`** | No cached Azure CLI credentials |
| `%USERPROFILE%\.ssh` | `known_hosts`, `known_hosts.old` only | No private SSH key or `~/.ssh/config` for `yantrik-server` |
| `netlify --version` / plugin accounts | **Unavailable** (`netlify CLI not installed`) | No Netlify account linked to workspace |
| `Resolve-DnsName yantrik.codes` | `A 75.2.60.5` | Live production site (Netlify load balancer — untouched) |
| `Resolve-DnsName staging.yantrik.codes` | `DNS name does not exist` | Needs additive `CNAME` record after new Netlify site creation |
| `Resolve-DnsName api-staging.yantrik.codes` | `DNS name does not exist` | Needs additive `A` record pointing to `yantrik-server` public IP |
| **VM `yantrik-server` (`Yantrik-rg`)** | **Unverified locally** | Power state, OS, VM size, Public IP, disk/RAM, and active services require owner Azure Portal / Cloud Shell inspection |

---

## 3. Exact Azure Portal & VM Inspection Steps (Read-Only)

Run these read-only checks in **Azure Portal** (`Resource groups -> Yantrik-rg -> yantrik-server`) or **Azure Cloud Shell (Bash)** before approving any changes:

```bash
# 1. Inspect VM state, Public IP, size, OS
az vm show -g Yantrik-rg -n yantrik-server -d \
  --query "{name:name, powerState:powerState, publicIps:publicIps, os:storageProfile.osDisk.osType, size:hardwareProfile.vmSize}" \
  -o json

# 2. Check NSG inbound rules (verify ports 22, 80, 443)
az network nsg list -g Yantrik-rg -o table

# 3. Once SSH-connected to yantrik-server, inspect running services, reverse proxy, disk, and RAM:
ssh <admin-user>@<vm-public-ip> "
  lsb_release -a 2>/dev/null || cat /etc/os-release;
  python3 --version;
  free -h;
  df -h;
  sudo ss -tlnp | grep -E '80|443|8000|8001';
  sudo systemctl status nginx caddy uvicorn yantrik --no-pager 2>/dev/null;
  ls -la /etc/nginx/sites-enabled/ /etc/caddy/ /opt/ /srv/ 2>/dev/null;
  docker --version 2>/dev/null || echo 'docker not installed'
"
```

---

## 4. Phase B & D — Code & Staging Preparation Completed

### 4.1 Real Split-Origin Gaps Found & Fixed in Source Code

During inspection of Phase 1–11 code, two staging blockers were identified and resolved for separate Netlify (`staging.yantrik.codes`) + Azure VM (`api-staging.yantrik.codes`) hosting:

1. **Frontend API Base URL was hardcoded to `/api`:**
   - Updated [`frontend/src/lib/api.ts`](file:///c:/Users/ASUS/Downloads/modified_files/Yantrik-main/Yantrik/frontend/src/lib/api.ts) with `getApiBaseUrl()` / `API_BASE_URL` reading `VITE_API_URL` (defaulting cleanly to `/api` when unset so Vite dev proxy, single-origin FastAPI, and Electron Desktop remain unchanged).
   - Updated ZIP project export `fetch()` in [`frontend/src/pages/ProjectPage.tsx`](file:///c:/Users/ASUS/Downloads/modified_files/Yantrik-main/Yantrik/frontend/src/pages/ProjectPage.tsx#L954) to use `API_BASE_URL`.
2. **Frontend WebSocket URLs were hardcoded to `window.location.host`:**
   - Netlify Edge does **not** proxy WebSocket upgrades via `_redirects`, so `wss://staging.yantrik.codes/api/chat/ws/...` would fail.
   - Added `getWsUrl(apiSubpath)` in [`frontend/src/lib/api.ts`](file:///c:/Users/ASUS/Downloads/modified_files/Yantrik-main/Yantrik/frontend/src/lib/api.ts) resolving `VITE_WS_URL` (or deriving `ws://`/`wss://` from `VITE_API_URL`), with fallback to `window.location.host`.
   - Updated both [`frontend/src/pages/ProjectPage.tsx`](file:///c:/Users/ASUS/Downloads/modified_files/Yantrik-main/Yantrik/frontend/src/pages/ProjectPage.tsx#L426) and [`frontend/src/pages/PublicProjectPage.tsx`](file:///c:/Users/ASUS/Downloads/modified_files/Yantrik-main/Yantrik/frontend/src/pages/PublicProjectPage.tsx#L54), plus Vite types in [`frontend/src/vite-env.d.ts`](file:///c:/Users/ASUS/Downloads/modified_files/Yantrik-main/Yantrik/frontend/src/vite-env.d.ts).
3. **Persistent SQLite Directory Creation & Production Sandbox Enforcement:**
   - Updated [`backend/core/database.py`](file:///c:/Users/ASUS/Downloads/modified_files/Yantrik-main/Yantrik/backend/core/database.py) (`_ensure_db_dir`) and [`backend/migrate.py`](file:///c:/Users/ASUS/Downloads/modified_files/Yantrik-main/Yantrik/backend/migrate.py) so custom persistent paths (e.g., `/var/lib/yantrik-staging/yantrik_staging.db`) automatically create missing parent folders.
   - Updated [`backend/core/agent_safety.py`](file:///c:/Users/ASUS/Downloads/modified_files/Yantrik-main/Yantrik/backend/core/agent_safety.py) to use centralized `is_production()` enforcement and add `--cap-drop=ALL` + `--security-opt=no-new-privileges` to Docker sandbox runs.
   - Updated [`backend/.env.staging.example`](file:///c:/Users/ASUS/Downloads/modified_files/Yantrik-main/Yantrik/backend/.env.staging.example) to default `SANDBOX_RUNNER=tempdir` (`ALLOW_WEB_TERMINAL=false`, blocking host shell execution until Docker isolation is verified on `yantrik-server`) and set `FREE_UNTIL=2027-06-20`.

### 4.2 Staging Architecture & Files Prepared

| Component | Prepared File | Configuration Summary |
|-----------|---------------|-----------------------|
| **Staging Backend URL** | [`deploy/staging/nginx-api-staging.conf`](file:///c:/Users/ASUS/Downloads/modified_files/Yantrik-main/Yantrik/deploy/staging/nginx-api-staging.conf) | `https://api-staging.yantrik.codes` -> `127.0.0.1:8001` with `Upgrade`/`Connection` WebSocket headers & 3600s timeouts |
| **Alternative Proxy (Caddy)** | [`deploy/staging/Caddyfile.api-staging`](file:///c:/Users/ASUS/Downloads/modified_files/Yantrik-main/Yantrik/deploy/staging/Caddyfile.api-staging) | `api-staging.yantrik.codes { reverse_proxy 127.0.0.1:8001 }` |
| **Backend systemd Service** | [`deploy/staging/yantrik-staging.service`](file:///c:/Users/ASUS/Downloads/modified_files/Yantrik-main/Yantrik/deploy/staging/yantrik-staging.service) | Runs in `/opt/yantrik-staging/backend` on **`127.0.0.1:8001` (`--workers 1`)** — single worker required because `ConnectionManager.rooms` & `AgentRuntimeRegistry` futures are in-process |
| **Backend Env Template** | [`backend/.env.staging.example`](file:///c:/Users/ASUS/Downloads/modified_files/Yantrik-main/Yantrik/backend/.env.staging.example) | `ENVIRONMENT=production`, `DB_PATH=/var/lib/yantrik-staging/yantrik_staging.db`, `ALLOWED_ORIGINS=https://staging.yantrik.codes`, `ALLOW_WEB_TERMINAL=false`, `SANDBOX_RUNNER=tempdir` |
| **Frontend Netlify Config** | [`frontend/netlify.toml`](file:///c:/Users/ASUS/Downloads/modified_files/Yantrik-main/Yantrik/frontend/netlify.toml) | `npm run build`, publish `dist`, SPA redirect `/* -> /index.html 200`, security headers |
| **Frontend Env Template** | [`frontend/.env.staging.example`](file:///c:/Users/ASUS/Downloads/modified_files/Yantrik-main/Yantrik/frontend/.env.staging.example) | `VITE_API_URL=https://api-staging.yantrik.codes`, `VITE_WS_URL=wss://api-staging.yantrik.codes`, empty Supabase vars (local JWT auth) |
| **Reference Sandbox Image** | [`deploy/staging/Dockerfile.sandbox`](file:///c:/Users/ASUS/Downloads/modified_files/Yantrik-main/Yantrik/deploy/staging/Dockerfile.sandbox) | Reference image spec (disabled until Docker isolation is verified on VM) |

---

## 5. Proposed Actions Requiring Explicit Owner Approval Before Execution

Do **not** execute Steps 1–4 below until you confirm VM state and approve:

| Step | Proposed Action | Scope & Safety Guard | Target |
|------|-----------------|----------------------|--------|
| **1** | Start Azure VM `yantrik-server` (if `PowerState` is stopped/deallocated) | Only if stopped; confirms Public IP & NSG `80/443` | Azure RG `Yantrik-rg` |
| **2** | Create staging folder `/opt/yantrik-staging` + DB dir `/var/lib/yantrik-staging` and start `yantrik-staging.service` on port `8001` | Completely separate from `/opt/yantrik`, port `8000`, and any production DB | Azure VM `yantrik-server` |
| **3** | Create a **new** Netlify site from `frontend/` and add custom domain `staging.yantrik.codes` | Never touches `loquacious-kelpie-fc8ad3.netlify.app` or `yantrik.codes` | Netlify staging site |
| **4** | Add two **new** DNS records at Name.com (`A` for `api-staging`, `CNAME` for `staging`) and run Certbot TLS for `api-staging.yantrik.codes` | Additive subdomains only; apex `@` and `www` stay untouched | Name.com DNS + VM Nginx/Caddy |

---

## 6. Exact Manual Deployment Instructions (After Approval)

### 6.1 Azure VM Staging Backend (`/opt/yantrik-staging`)

1. Copy the repaired `backend/` folder into `/opt/yantrik-staging/backend` (for example via `scp`/`rsync` from `C:\Users\ASUS\Downloads\modified_files\Yantrik-main\Yantrik\backend`, excluding `venv/`, `.env`, `hive.db`, `__pycache__/`).
2. SSH into `yantrik-server` and prepare Python + persistent DB:
   ```bash
   sudo useradd --system --home /opt/yantrik-staging --shell /usr/sbin/nologin yantrik 2>/dev/null || true
   sudo mkdir -p /opt/yantrik-staging /var/lib/yantrik-staging
   sudo chown -R yantrik:yantrik /opt/yantrik-staging /var/lib/yantrik-staging

   cd /opt/yantrik-staging/backend
   python3 -m venv venv
   ./venv/bin/pip install --upgrade pip
   ./venv/bin/pip install -r requirements.txt

   cp .env.staging.example .env
   # Generate fresh secrets (never reuse historical secrets):
   python3 -c 'import secrets; print("JWT_SECRET=" + secrets.token_hex(32)); print("ENCRYPTION_SECRET=" + secrets.token_hex(32))'
   # Put those two generated values into /opt/yantrik-staging/backend/.env and set chmod 600 .env
   chmod 600 .env

   sudo -u yantrik bash -c 'set -a; source /opt/yantrik-staging/backend/.env; set +a; /opt/yantrik-staging/backend/venv/bin/python /opt/yantrik-staging/backend/migrate.py'
   ```
3. Install & start the isolated systemd service on port **`8001`**:
   ```bash
   sudo cp /opt/yantrik-staging/deploy/staging/yantrik-staging.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now yantrik-staging.service
   curl -fsS http://127.0.0.1:8001/api/health
   ```
4. Configure Name.com DNS (add **only** new records):
   - Type **`A`**, Host **`api-staging`**, Answer **`<yantrik-server-public-ip>`**, TTL **`300`**
5. Configure **separate** HTTPS reverse proxy (Nginx or Caddy — pick whichever already runs on the VM):
   - **If Nginx:** copy `deploy/staging/nginx-api-staging.conf` to `/etc/nginx/sites-available/api-staging.yantrik.codes`, symlink into `/etc/nginx/sites-enabled/`, run `sudo nginx -t`, run `sudo certbot --nginx -d api-staging.yantrik.codes`, then `sudo systemctl reload nginx`.
   - **If Caddy:** add `deploy/staging/Caddyfile.api-staging` to `/etc/caddy/conf.d/api-staging.caddy` and run `sudo caddy validate` + `sudo systemctl reload caddy`.
6. *(Optional — ONLY after verifying Docker daemon on VM)* Test Docker isolation before enabling `SANDBOX_RUNNER=docker`:
   ```bash
   docker run --rm --network=none --memory=256m --cpus=0.5 --pids-limit=64 --cap-drop=ALL --security-opt=no-new-privileges python:3.12-slim python -c "print('sandbox ok')"
   ```
   Only if that succeeds with network blocked, build `yantrik-sandbox` (or keep `python:3.12-slim`) and set `SANDBOX_RUNNER=docker` in `/opt/yantrik-staging/backend/.env`, then restart `yantrik-staging.service`.

### 6.2 Netlify Staging Frontend (`staging.yantrik.codes`)

1. In Netlify Dashboard -> **Add new site -> Deploy manually** (or **Import from a separate staging branch/fork**, **not** modifying the existing production site):
   - Set **Base directory**: `frontend`
   - Set **Build command**: `npm run build`
   - Set **Publish directory**: `frontend/dist` (relative to base: `dist`)
   - Set Netlify Site **Environment variables**:
     - `VITE_API_URL` = `https://api-staging.yantrik.codes`
     - `VITE_WS_URL` = `wss://api-staging.yantrik.codes`
     - `VITE_SUPABASE_URL` = *(leave blank / unset)*
     - `VITE_SUPABASE_ANON_KEY` = *(leave blank / unset)*
   - *(Or for a manual drag-and-drop build locally into a separate Netlify staging site)* build with staging env vars into a temporary folder and upload `dist/` to the new staging site.
2. In Netlify Staging Site -> **Domain management -> Add domain alias**: `staging.yantrik.codes`.
3. In Name.com DNS (additive only):
   - Type **`CNAME`**, Host **`staging`**, Answer **`<new-staging-site>.netlify.app`**, TTL **`300`**.
4. Issue Let's Encrypt TLS certificate inside the Netlify staging site domain panel.

---

## 7. Alternative Hosting Plan (If Azure VM `yantrik-server` Is Deallocated / Inaccessible / Insufficient)

If inspecting `Yantrik-rg / yantrik-server` shows the VM cannot be started (e.g., billing/subscription block) or lacks resources/Docker support:
- Keep **Netlify** for `staging.yantrik.codes`, and deploy `backend/` as a single-worker (`--workers 1`) container/service on **Fly.io**, **Railway**, or **Render** (with a mounted persistent volume at `/var/lib/yantrik-staging` for SQLite `DB_PATH`, HTTPS/WSS edge proxy built-in, pointing `api-staging.yantrik.codes` CNAME to that provider). Same `backend/.env.staging.example` and frontend `VITE_API_URL`/`VITE_WS_URL` work identically.

---

## 8. Local Verification Results (Run After Final Phase 12 Edits)

Live staging URLs (`https://api-staging.yantrik.codes`, `https://staging.yantrik.codes`) are **NOT tested** because cloud deployment has not occurred yet. Locally, all checks passed after the final Phase 12 edits:

| Check | Status | Details |
|-------|--------|---------|
| **Backend Test Suite** (`python -m unittest discover -s tests -v`) | **PASS — 16/16 (8.958s)** | `test_api.py` (**8 tests**, including nested staging `DB_PATH` parent-dir creation & prod shell execution block) + `test_autonomous_agent.py` (**8 tests**) |
| **Frontend Tests** (`npm run test`) | **PASS — 2 files, 8/8 (4.48s)** | Includes new split-origin `getApiBaseUrl` & `getWsUrl` staging resolution tests |
| **TypeScript Check** (`npx tsc --noEmit`) | **PASS (exit 0)** | Zero compiler errors |
| **Frontend Default Build** (`npm run build`) | **PASS (7.70s)** | Preserves same-origin `/api` for local/Electron builds |
| **Frontend Staging Build** (`VITE_API_URL=https://api-staging.yantrik.codes`, `VITE_WS_URL=wss://api-staging.yantrik.codes`) | **PASS (7.29s)** | Verified `STAGING_BUILD_EXIT=0` and `BUNDLE_DOMAIN_REFS=1` (`api-staging.yantrik.codes` compiled into JS bundle) |

---

## 9. Phase C & E Post-Deployment Verification Checklist (To Run Once Deployed)

Once DNS, Azure VM staging, and Netlify staging are live:
1. `curl -i https://api-staging.yantrik.codes/api/health` -> expect `200 OK` (`{"status":"ok","version":"1.0.0"}`) and strict CORS response header only for `Origin: https://staging.yantrik.codes`.
2. Open `https://staging.yantrik.codes` -> Sign up a test user (local JWT auth) -> Sign in -> refresh page -> verify `/api/auth/me` persists session.
3. Create staging project -> test a second user cannot access the project (`403 Forbidden` isolation).
4. Add user's Groq API key via **Profile -> API Keys** -> open project IDE -> verify WebSocket connects (`wss://api-staging.yantrik.codes/api/chat/ws/<id>`).
5. Run Agent Mode task -> verify multi-file creation, diff accept/reject, and live activity stream; test terminal execution only if Docker sandbox or Desktop Electron is connected.
6. Run `sudo systemctl restart yantrik-staging` on VM -> refresh `https://staging.yantrik.codes` -> confirm user, project, files, and messages persist in `/var/lib/yantrik-staging/yantrik_staging.db`.

---

## 10. Rollback Instructions (Zero Impact on Production `yantrik.codes`)

If staging needs to be torn down or rolled back:
1. **VM backend:** `sudo systemctl disable --now yantrik-staging` and remove `/etc/nginx/sites-enabled/api-staging.yantrik.codes` (then `sudo systemctl reload nginx`), leaving port `8000` and production folders completely untouched.
2. **Netlify staging:** Delete or unpublish ONLY the new staging Netlify site; leave `loquacious-kelpie-fc8ad3.netlify.app` untouched.
3. **DNS:** Delete ONLY the additive `staging` (`CNAME`) and `api-staging` (`A`) records in Name.com; leave `@` (`75.2.60.5`) and `www` untouched.
