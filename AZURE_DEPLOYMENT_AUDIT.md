# Yantrik — Azure & Production Architecture Audit

**Audit Date:** 2026-12-03  
**Mode:** Strictly read-only inspection (no Azure resources started, stopped, restarted, or modified; live `yantrik.codes` untouched).

---

## 1. Executive Summary

Public DNS and HTTP edge inspection reveals a **critical split between the documented Azure VM architecture and what is actually serving `yantrik.codes` today**:

- **`yantrik.codes` is currently served by Netlify (`loquacious-kelpie-fc8ad3.netlify.app`), NOT by an Azure VM.**
- **FastAPI is NOT reachable through `yantrik.codes`:** `GET https://yantrik.codes/api/health` returns **HTTP `404 Not Found`** directly from Netlify, and no `api.yantrik.codes` / `backend.yantrik.codes` subdomain resolves in DNS.
- **Azure VM `yantrik-server` (`Yantrik-rg`) status could not be queried from this local workstation** because Azure CLI (`az`), Azure PowerShell (`Az`), `~/.azure`, and `~/.ssh/config` are not installed/configured on this machine.

---

## 2. Audit Findings Table

| Component | Status / Finding | Verification Source |
|-----------|-----------------|---------------------|
| **Azure VM `yantrik-server`** | **Unverified locally** (cannot confirm running vs. stopped without Azure credentials/CLI) | Checked `Get-Command az`, `Get-Module -ListAvailable Az*`, `~/.azure`, `~/.ssh/config` — none present on host |
| **Resource Group `Yantrik-rg`** | **Unverified locally** | Requires `az` CLI login / Azure Portal access |
| **VM Public IP & NSG** | **Unverified locally** | Not present in repository or local host config |
| **Domain `yantrik.codes` DNS Provider** | **Name.com** (`ns1hwy.name.com`, `ns2fgv.name.com`, `ns3hjx.name.com`, `ns4dfh.name.com`) — **not** Azure DNS and **not** Cloudflare | Observed via `Resolve-DnsName yantrik.codes -Type NS` |
| **Apex (`yantrik.codes`) `A` Record** | **`75.2.60.5`** (Netlify apex load balancer; `SOA: hostmaster.nsone.net`) | Observed via `Resolve-DnsName yantrik.codes -Type A` |
| **`www.yantrik.codes` `CNAME`** | **`loquacious-kelpie-fc8ad3.netlify.app`** | Observed via `Resolve-DnsName www.yantrik.codes -Type CNAME` |
| **Subdomains (`api`, `backend`, `server`, `app`, `ws`, `staging`)** | **None resolve in DNS** | Observed via `Resolve-DnsName` |
| **Frontend Deployment** | **Deployed separately on Netlify** (`Server: Netlify`, `Cache-Status: "Netlify Edge"`, `200 OK`, `817` bytes) | Observed via read-only HTTPS `HEAD` & `GET /index.html` |
| **FastAPI Backend on `yantrik.codes`** | **Not served at `yantrik.codes/api/*`** (`GET https://yantrik.codes/api/health` -> `404 Not Found`) | Observed via read-only HTTPS `GET` |
| **Nginx / Caddy Config** | **No config in repository**; cannot inspect VM filesystem without SSH/Azure access | Repository search + local `~/.ssh/config` check |
| **Automatic Deployment** | **No in-repo CI/CD** (`.github/workflows/`, `Dockerfile`, `netlify.toml`, `_redirects` absent); **external GitHub -> Netlify / webhook auto-deploy may exist** on `Yantrik-collab-coding/Yantrik` | Repository file audit (external GitHub/Netlify dashboards require owner login) |

---

## 3. Recommended Verification Commands for the Owner (Read-Only)

Run these in **Azure Cloud Shell** (or on a workstation logged into `az login`) to confirm `Yantrik-rg` / `yantrik-server` state before any staging/cutover work:

```bash
# 1. Confirm VM power state (running vs. stopped/deallocated) and Public IP
az vm show -g Yantrik-rg -n yantrik-server -d \
  --query "{name:name, powerState:powerState, publicIps:publicIps, fqdns:fqdns, os:storageProfile.osDisk.osType}" \
  -o json

# 2. List all resources and NSG inbound rules in Yantrik-rg
az resource list -g Yantrik-rg -o table
az network nsg list -g Yantrik-rg -o json

# 3. SSH into yantrik-server (read-only checks for Nginx/Caddy & FastAPI service)
ssh <admin-user>@<vm-public-ip> "
  sudo systemctl status nginx caddy yantrik uvicorn --no-pager;
  sudo ss -tlnp | grep -E '80|443|8000';
  ls -la /etc/nginx/sites-enabled/ /etc/caddy/ 2>/dev/null
"
```

Also verify in:
- **GitHub:** `https://github.com/Yantrik-collab-coding/Yantrik/settings/hooks` and **Settings → GitHub Apps** (confirm whether Netlify or an Azure webhook triggers on push to `main`).
- **Netlify:** Site `loquacious-kelpie-fc8ad3` → **Site configuration → Build & deploy** and **Environment variables** (confirm whether `VITE_SUPABASE_URL` points to the deleted `ozcvslyyixfqmwigbwiu.supabase.co` project).

---

## 4. Recommended Staging & Target Production Topology

Yantrik is designed for **single-origin hosting** (`backend/main.py` serves `frontend/dist` and handles `/api/*` + `/api/chat/ws/*` WebSockets on the same origin):

1. **Recommended Production / Staging Topology (Single-Origin VM):**
   - Run FastAPI (`uvicorn main:app --host 127.0.0.1 --port 8000 --workers 1`) on the VM with `frontend/dist` built and served by FastAPI (or Nginx/Caddy static + `/api` reverse proxy).
   - Terminate TLS (Let's Encrypt) via **Caddy** or **Nginx** in front of `127.0.0.1:8000` with WebSocket upgrade headers enabled for `/api/chat/ws/*`.
   - Point Name.com `A` record for `staging.yantrik.codes` (and eventually `yantrik.codes` if consolidating off Netlify) to the VM's public IP.
   - Use the provided staging templates ([`backend/.env.staging.example`](./backend/.env.staging.example) and [`frontend/.env.staging.example`](./frontend/.env.staging.example)) with `ENVIRONMENT=production`, `ALLOW_WEB_TERMINAL=false`, `SANDBOX_RUNNER=docker`, and empty Supabase variables to use built-in local JWT authentication.
2. **Alternative (Keep Netlify Frontend + Separate Backend VM):**
   - Point an `api.yantrik.codes` `A` record to `yantrik-server` (TLS via Caddy/Nginx), set `ALLOWED_ORIGINS=https://yantrik.codes,https://www.yantrik.codes` on the backend, and configure Netlify `_redirects` / `VITE_API_URL` so `/api/*` and WebSockets reach `api.yantrik.codes` (currently missing).
