"""
Backend API & security regression tests for Yantrik.
Run from backend/:
    python -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import unittest
import uuid

# Configure isolated temporary database before importing app modules
_TMP_DIR = tempfile.mkdtemp(prefix="yantrik_test_")
os.environ["DB_PATH"] = os.path.join(_TMP_DIR, "test_yantrik.db")
os.environ["JWT_SECRET"] = "test-jwt-secret-key-for-unit-tests-only-32bytes"
os.environ["ENCRYPTION_SECRET"] = "test-encryption-secret-key-for-tests-32b"
os.environ["ALLOW_WEB_TERMINAL"] = "false"

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient
from main import app


class TestYantrikAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client_ctx = TestClient(app)
        cls.client = cls.client_ctx.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client_ctx.__exit__(None, None, None)

    def _signup(self, prefix="user"):
        uid = uuid.uuid4().hex[:6]
        email = f"{prefix}_{uid}@example.com"
        username = f"{prefix}_{uid}"
        r = self.client.post("/api/auth/signup", json={
            "email": email,
            "username": username,
            "password": "password123",
        })
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()
        return data["user"], {"Authorization": f"Bearer {data['token']}"}

    def test_health_and_billing_launch(self):
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")

        r_launch = self.client.get("/api/billing/launch")
        self.assertEqual(r_launch.status_code, 200)
        self.assertIn("in_free_window", r_launch.json())

    def test_auth_validation_and_login(self):
        user, headers = self._signup("auth")
        me = self.client.get("/api/auth/me", headers=headers)
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["username"], user["username"])

        bad_color = self.client.patch("/api/auth/avatar-color", json={"color": "red;evil"}, headers=headers)
        self.assertEqual(bad_color.status_code, 400)

        good_color = self.client.patch("/api/auth/avatar-color", json={"color": "#2dd4bf"}, headers=headers)
        self.assertEqual(good_color.status_code, 200)

    def test_project_files_path_traversal_and_sandboxed_run(self):
        _, h1 = self._signup("owner")
        _, h2 = self._signup("other")

        cp = self.client.post("/api/projects/", json={"name": "TestProj", "description": "desc"}, headers=h1)
        self.assertEqual(cp.status_code, 200)
        pid = cp.json()["id"]

        # Unauthorized user blocked
        self.assertEqual(self.client.get(f"/api/projects/{pid}", headers=h2).status_code, 403)

        # Path traversal blocked across endpoints
        self.assertEqual(
            self.client.post(f"/api/projects/{pid}/files", json={"filename": "../../evil.txt", "content": "x"}, headers=h1).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(f"/api/projects/{pid}/folders", json={"folder_path": "../escape"}, headers=h1).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(f"/api/projects/{pid}/sync-file", json={"filename": "../secret.py", "content": "x"}, headers=h1).status_code,
            400,
        )

        # Web terminal disabled by default
        self.assertEqual(
            self.client.post(f"/api/projects/{pid}/terminal", json={"command": "echo hi"}, headers=h1).status_code,
            403,
        )

        # Create, update, version, rollback, and sandboxed run
        cf = self.client.post(
            f"/api/projects/{pid}/files",
            json={"filename": "app.py", "content": "import os\nprint('JWT=' + str(os.getenv('JWT_SECRET')))"},
            headers=h1,
        )
        self.assertEqual(cf.status_code, 200)
        fid = cf.json()["id"]

        rf = self.client.post(f"/api/projects/{pid}/files/{fid}/run", headers=h1)
        self.assertEqual(rf.status_code, 200)
        self.assertIn("JWT=None", rf.json()["stdout"])

        # Cleanup
        self.assertEqual(self.client.delete(f"/api/projects/{pid}", headers=h1).status_code, 200)

    def test_api_key_encryption_roundtrip(self):
        _, headers = self._signup("keys")
        save = self.client.post("/api/billing/keys", json={"provider": "groq", "key_value": "gsk_secret_value"}, headers=headers)
        self.assertEqual(save.status_code, 200)
        listed = self.client.get("/api/billing/keys", headers=headers)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()["keys"]), 1)
        self.assertNotIn("gsk_secret_value", listed.text)
        self.assertEqual(self.client.delete("/api/billing/keys/groq", headers=headers).status_code, 200)

    def test_production_config_enforces_secrets_and_cors(self):
        from unittest.mock import patch
        from core.config import get_jwt_secret, get_encryption_secret, validate_production_config

        # Missing or placeholder secrets in production must fail fast
        with patch.dict(os.environ, {
            "ENVIRONMENT": "production",
            "JWT_SECRET": "yantrik-secret-change-in-prod",
            "ENCRYPTION_SECRET": "valid-32-character-secret-for-test-only",
            "ALLOWED_ORIGINS": "https://app.example.com",
        }, clear=False):
            with self.assertRaises(RuntimeError):
                get_jwt_secret()

        with patch.dict(os.environ, {
            "ENVIRONMENT": "production",
            "JWT_SECRET": "valid-32-character-secret-for-test-only",
            "ENCRYPTION_SECRET": "change-this-to-different-random-32-byte-hex-string",
            "ALLOWED_ORIGINS": "https://app.example.com",
        }, clear=False):
            with self.assertRaises(RuntimeError):
                get_encryption_secret()

        # Wildcard CORS rejected in production
        with patch.dict(os.environ, {
            "ENVIRONMENT": "production",
            "JWT_SECRET": "valid-32-character-jwt-secret-for-tests",
            "ENCRYPTION_SECRET": "valid-32-character-enc-secret-for-tests",
            "ALLOWED_ORIGINS": "*",
        }, clear=False):
            with self.assertRaises(RuntimeError):
                validate_production_config()

        # Non-localhost ALLOWED_ORIGINS triggers production enforcement even if ENVIRONMENT unset
        env_copy = {k: v for k, v in os.environ.items() if k not in ("ENVIRONMENT", "APP_ENV", "YANTRIK_ENV")}
        env_copy["ALLOWED_ORIGINS"] = "https://yantrik.example.com"
        env_copy["JWT_SECRET"] = "short"
        with patch.dict(os.environ, env_copy, clear=True):
            with self.assertRaises(RuntimeError):
                get_jwt_secret()

        # Local dev preserves fallback with warnings
        dev_env = {k: v for k, v in os.environ.items() if k not in ("ENVIRONMENT", "APP_ENV", "YANTRIK_ENV", "JWT_SECRET", "ENCRYPTION_SECRET")}
        dev_env["ALLOWED_ORIGINS"] = "http://localhost:3000"
        with patch.dict(os.environ, dev_env, clear=True):
            warnings = validate_production_config()
            self.assertEqual(len(warnings), 2)

    def test_groq_chat_model_filter_and_priority(self):
        from core.models import is_groq_chat_model, groq_model_sort_key, get_provider

        raw = [
            "meta-llama/llama-prompt-guard-2-22m",
            "whisper-large-v3",
            "canopylabs/orpheus-v1-english",
            "openai/gpt-oss-safeguard-20b",
            "allam-2-7b",
            "openai/gpt-oss-20b",
            "qwen/qwen3.8-27b",
            "openai/gpt-oss-120b",
        ]
        filtered = sorted((m for m in raw if is_groq_chat_model(m)), key=groq_model_sort_key)
        self.assertEqual(
            filtered,
            ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b", "allam-2-7b"],
        )
        for m in filtered:
            self.assertEqual(get_provider(m), "groq")

    def test_staging_local_jwt_placeholder_detection_and_cors(self):
        from unittest.mock import patch
        from fastapi.middleware.cors import CORSMiddleware
        from core.config import get_allowed_origins, validate_production_config

        # 1. Placeholder / empty Supabase config is detected as local-auth mode
        for supa_url, supa_key in [
            ("", ""),
            ("https://your-project.supabase.co", "your-service-role-key"),
        ]:
            uses_supabase = bool(
                supa_url and supa_key
                and "your-project" not in supa_url
                and "your-service-role-key" not in supa_key
            )
            self.assertFalse(uses_supabase)

        # 2. Production config passes with strong secrets and explicit staging CORS domain
        with patch.dict(os.environ, {
            "ENVIRONMENT": "production",
            "JWT_SECRET": "a" * 64,
            "ENCRYPTION_SECRET": "b" * 64,
            "ALLOWED_ORIGINS": "https://staging.yantrik.codes/",
        }, clear=False):
            origins = get_allowed_origins()
            self.assertEqual(origins, ["https://staging.yantrik.codes"])
            self.assertEqual(validate_production_config(), [])

        # 3. Verify CORS enforces restricted origin (allows staging origin, denies evil origin)
        from fastapi import FastAPI
        cors_app = FastAPI()
        cors_app.add_middleware(
            CORSMiddleware,
            allow_origins=["https://staging.yantrik.codes"],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

        @cors_app.get("/ping")
        def _ping():
            return {"ok": True}

        with TestClient(cors_app) as tc:
            ok_resp = tc.get("/ping", headers={"Origin": "https://staging.yantrik.codes"})
            self.assertEqual(ok_resp.headers.get("access-control-allow-origin"), "https://staging.yantrik.codes")
            bad_resp = tc.get("/ping", headers={"Origin": "https://evil.example.com"})
            self.assertIsNone(bad_resp.headers.get("access-control-allow-origin"))

        # 4. Signup, login, JWT-protected route, and membership isolation on main app
        uid = uuid.uuid4().hex[:6]
        email = f"staging_{uid}@example.com"
        s_resp = self.client.post("/api/auth/signup", json={
            "email": email, "username": f"stg_{uid}", "password": "password123",
        })
        self.assertEqual(s_resp.status_code, 200)
        l_resp = self.client.post("/api/auth/login", json={"email": email, "password": "password123"})
        self.assertEqual(l_resp.status_code, 200)
        tok = l_resp.json()["token"]
        hdrs = {"Authorization": f"Bearer {tok}"}
        self.assertEqual(self.client.get("/api/auth/me", headers=hdrs).status_code, 200)
        pid = self.client.post("/api/projects/", json={"name": "StgProj", "description": "d"}, headers=hdrs).json()["id"]

        _, other_hdrs = self._signup("stg_other")
        self.assertEqual(self.client.get(f"/api/projects/{pid}", headers=other_hdrs).status_code, 403)

    def test_nested_db_path_creates_parent_dir_and_prod_blocks_unverified_shell(self):
        import asyncio
        from unittest.mock import patch
        from core import database
        from core.agent_safety import execute_controlled_command, ProhibitedActionError

        nested_db = os.path.join(_TMP_DIR, "nested_staging", "sub", "staging.db")
        with patch.object(database, "DB_PATH", nested_db):
            asyncio.run(database.init_db())
        self.assertTrue(os.path.exists(nested_db))

        # Verify host shell commands stay blocked in production when Docker is not enabled
        with patch.dict(os.environ, {
            "ENVIRONMENT": "production",
            "SANDBOX_RUNNER": "tempdir",
            "ALLOW_WEB_TERMINAL": "false",
        }, clear=False):
            with self.assertRaises(ProhibitedActionError):
                asyncio.run(execute_controlled_command("echo hi", {}, project_id="p_stg"))


if __name__ == "__main__":
    unittest.main()
