# Environment Variable Reference

## Backend (`backend/.env`)

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `ENVIRONMENT` | **Yes (Prod)** | `development` | Set to `production` on hosted servers (also auto-detected if `ALLOWED_ORIGINS` includes non-localhost origins). Enforces 32+ char non-placeholder `JWT_SECRET`/`ENCRYPTION_SECRET` and disallows `*` in `ALLOWED_ORIGINS`. |
| `JWT_SECRET` | **Yes (Prod)** | `yantrik-secret-change-in-prod` (dev only) | HMAC-SHA256 secret used to sign/verify Yantrik session JWTs (`core/auth.py`). **Startup fails in production if missing or placeholder.** |
| `ENCRYPTION_SECRET` | **Yes (Prod)** | `yantrik-default-change-in-prod-please` (dev only) | Secret used to derive the SHA-256 Fernet key for encrypting user LLM API keys in `user_api_keys` (`core/encryption.py`). **Startup fails in production if missing or placeholder.** Changing this invalidates previously saved keys. |
| `DB_PATH` | No | `hive.db` | Path to the SQLite database file (`core/database.py` and `migrate.py`). |
| `ALLOWED_ORIGINS` | **Yes (Prod)** | `http://localhost:3000,http://localhost:5173,http://localhost:8000` | Comma-separated CORS allowed origins (`main.py`). |
| `FRONTEND_URL` | No | `http://localhost:3000` | Frontend origin URL (used by optional Stripe redirect flows). |
| `ALLOW_WEB_TERMINAL` | No | `false` | Enables `POST /api/projects/{id}/terminal` shell execution in web mode. **Keep `false` on hosted/multi-tenant servers.** Electron desktop uses local `node-pty` instead. |
| `SANDBOX_RUNNER` | No | `tempdir` | Command sandbox backend for autonomous agent execution (`tempdir` for local dev, `docker` for hosted multi-tenant isolation with `--network=none`). |
| `SANDBOX_DOCKER_IMAGE` | No | `python:3.12-slim` | Container image used when `SANDBOX_RUNNER=docker`. |
| `SUPABASE_URL` | Optional | `""` | Supabase project URL for verifying Supabase access tokens via `/api/auth/supabase`. When unset or placeholder, local auth is used. |
| `SUPABASE_SERVICE_KEY` | Optional | `""` | Supabase `service_role` key sent as `apikey` when verifying tokens against `/auth/v1/user`. Keep strictly secret on the backend. |
| `LAUNCH_DATE` | No | `2026-03-20` | Informational launch date (`YYYY-MM-DD`) returned by `GET /api/billing/launch`. |
| `FREE_UNTIL` | No | `2026-06-20` | End date (`YYYY-MM-DD`) of the promotional launch window (`core/launch.py`). |
| `PORT` | No | `8000` | Optional port hint set by Electron `main.js`. |
| `GROQ_API_KEY` | No | `""` | Optional server fallback used only for live model listing (`GET /api/projects/models/live`); agent calls strictly require each user's own saved key in `Profile → API Keys`. |
| `RAZORPAY_KEY_ID` | Inactive | `""` | Reserved for payment integration (currently disabled in `routers/billing.py`). |
| `RAZORPAY_KEY_SECRET` | Inactive | `""` | Reserved for payment integration (currently disabled in `routers/billing.py`). |
| `STRIPE_SECRET_KEY` | Inactive | `""` | Reserved for payment integration (currently disabled in `routers/billing.py`). |
| `STRIPE_PUBLISHABLE_KEY` | Inactive | `""` | Reserved for payment integration (currently disabled in `routers/billing.py`). |
| `STRIPE_WEBHOOK_SECRET` | Inactive | `""` | Reserved for payment integration (currently disabled in `routers/billing.py`). |
| `STRIPE_PRICE_BYOK` | Inactive | `""` | Reserved for payment integration (currently disabled in `routers/billing.py`). |
| `STRIPE_PRICE_OLLAMA` | Inactive | `""` | Reserved for payment integration (currently disabled in `routers/billing.py`). |

---

## Frontend (`frontend/.env`)

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `VITE_SUPABASE_URL` | Optional | `""` | Supabase project URL. When omitted or left as `https://your-project.supabase.co`, `AuthPage` automatically uses built-in local backend auth (`/api/auth/signup`, `/api/auth/login`). |
| `VITE_SUPABASE_ANON_KEY` | Optional | `""` | Supabase public `anon` key paired with `VITE_SUPABASE_URL`. Safe for client bundles when RLS is configured in Supabase. |
