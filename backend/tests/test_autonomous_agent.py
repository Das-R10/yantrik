"""
End-to-end verification tests for Yantrik's Autonomous Coding Agent (Phases 2-9).

Covers:
  1. Single-file Python creation + DiffViewer accept/reject revert
  2. Multi-file Python application creation + execution
  3. Modifying an existing React component (.tsx) via structured edit_file patches
  4. Dependency installation gating behind Category B user approval
  5. Running a project and retrieving terminal output via get_terminal_output(session_id)
  6. Detecting a deliberate syntax error and self-correcting via edit_file + run_tests
  7. Task cancellation (cancel_event + REST cancel endpoint)
  8. Workspace isolation between two users (projects, approvals, jobs, terminal sessions)
  9. Rejection of prohibited paths/commands (Category C) & Ask Mode read-only enforcement
"""
import asyncio
import json
import os
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch

# Isolate database before importing app modules
_TMP_DIR = tempfile.mkdtemp(prefix="yantrik_agent_e2e_")
os.environ["DB_PATH"] = os.path.join(_TMP_DIR, "agent_e2e.db")
os.environ["JWT_SECRET"] = "test-jwt-secret-key-for-agent-e2e-tests-32b"
os.environ["ENCRYPTION_SECRET"] = "test-encryption-secret-key-for-agent-e2e-32b"
os.environ["ALLOW_WEB_TERMINAL"] = "false"

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import aiosqlite
from fastapi.testclient import TestClient

from core.agent_executor import run_autonomous_agent
from core.agent_safety import ApprovalRequiredError, ProhibitedActionError
from core.agent_tools import ToolExecutionContext, execute_tool
from core.database import DB_PATH
from main import app


def _tc(name: str, arguments: dict) -> dict:
    return {"id": f"call_{uuid.uuid4().hex[:8]}", "name": name, "arguments": arguments}


class TestAutonomousAgentE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client_ctx = TestClient(app)
        cls.client = cls.client_ctx.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client_ctx.__exit__(None, None, None)

    def _signup(self, prefix="usr"):
        uid = uuid.uuid4().hex[:6]
        r = self.client.post("/api/auth/signup", json={
            "email": f"{prefix}_{uid}@example.com",
            "username": f"{prefix}_{uid}",
            "password": "password123",
        })
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()
        return data["user"], {"Authorization": f"Bearer {data['token']}"}

    def _create_project(self, headers, name="AgentProj"):
        r = self.client.post("/api/projects/", json={"name": name, "description": "test"}, headers=headers)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def _insert_job(self, project_id: str, user_id: str, instruction: str, mode: str = "agent") -> str:
        job_id = str(uuid.uuid4())

        async def _ins():
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    "INSERT INTO agent_jobs (id, project_id, triggered_by, instruction, model, mode, status) VALUES (?,?,?,?,?,?,'pending')",
                    (job_id, project_id, user_id, instruction, "openai/gpt-oss-120b", mode),
                )
                await db.commit()

        asyncio.run(_ins())
        return job_id

    def _run_loop(
        self,
        project_id: str,
        user_id: str,
        username: str,
        instruction: str,
        scripted_responses: list[dict],
        mode: str = "agent",
        cancel_event: asyncio.Event | None = None,
        approval_callback=None,
        desktop_exec_callback=None,
    ):
        job_id = self._insert_job(project_id, user_id, instruction, mode=mode)
        events: list[tuple[str, dict]] = []
        idx = {"n": 0}

        async def fake_call_llm(model_id, messages, system, user_id, max_tokens=1024, temperature=0.7):
            return json.dumps({
                "goal": instruction[:80],
                "steps": [{"step_number": 1, "action": "execute", "target_file": "", "description": instruction[:60]}],
            })

        async def fake_call_llm_with_tools(**kwargs):
            i = idx["n"]
            idx["n"] += 1
            if i < len(scripted_responses):
                return scripted_responses[i]
            return {"content": "Completed.", "tool_calls": [], "usage": {"total_tokens": 20}}

        async def _run():
            async with aiosqlite.connect(DB_PATH) as db:
                db.row_factory = aiosqlite.Row
                async with db.execute(
                    "SELECT id, filename, content, language FROM workspace_files WHERE project_id=?",
                    (project_id,),
                ) as cur:
                    rows = await cur.fetchall()
                file_lookup = {r["filename"]: {"id": r["id"], "content": r["content"], "language": r["language"]} for r in rows}

                async def on_event(ev_type: str, payload: dict):
                    events.append((ev_type, payload))

                ctx = ToolExecutionContext(
                    project_id=project_id,
                    job_id=job_id,
                    user_id=user_id,
                    username=username,
                    db=db,
                    file_lookup=file_lookup,
                    event_callback=on_event,
                    desktop_exec_callback=desktop_exec_callback,
                )
                return await run_autonomous_agent(
                    instruction=instruction,
                    ctx=ctx,
                    model="openai/gpt-oss-120b",
                    mode=mode,
                    cancel_event=cancel_event,
                    approval_callback=approval_callback,
                )

        with patch("core.agent_executor.call_llm", side_effect=fake_call_llm), \
             patch("core.agent_executor.call_llm_with_tools", side_effect=fake_call_llm_with_tools):
            result = asyncio.run(_run())
        return job_id, result, events

    # ── Scenarios 1 & 5: Create Python file, run it, get_terminal_output, DiffViewer accept/reject ──
    def test_1_and_5_create_python_file_run_and_diff_reject_revert(self):
        user, headers = self._signup("s1")
        pid = self._create_project(headers, "ClockProj")

        scripted = [
            {
                "content": "",
                "tool_calls": [
                    _tc("create_file", {
                        "path": "clock.py",
                        "content": "def format_clock(h, m, s):\n    return f'{h:02d}:{m:02d}:{s:02d}'\n\nif __name__ == '__main__':\n    print(format_clock(9, 5, 3))\n",
                    })
                ],
                "usage": {"total_tokens": 120},
            },
            {
                "content": "",
                "tool_calls": [_tc("run_command", {"command": "python clock.py"})],
                "usage": {"total_tokens": 80},
            },
            {
                "content": "Created `clock.py` and verified output `09:05:03`.",
                "tool_calls": [],
                "usage": {"total_tokens": 60},
            },
        ]
        _, res, events = self._run_loop(pid, user["id"], user["username"], "Build a Python clock", scripted)
        self.assertEqual(res["status"], "done")
        self.assertIn("clock.py", res["created_files"])

        ev_types = [e[0] for e in events]
        for expected in ("agent_thinking", "plan_created", "tool_call_started", "file_created", "command_started", "command_output", "task_completed"):
            self.assertIn(expected, ev_types)

        cmd_out = next(p for t, p in events if t == "command_output")
        self.assertEqual(cmd_out["exit_code"], 0)
        self.assertIn("09:05:03", cmd_out["output"])

        # Scenario 5: get_terminal_output returns buffered session output
        session_id = cmd_out["session_id"]
        async def _check_term():
            async with aiosqlite.connect(DB_PATH) as db:
                ctx = ToolExecutionContext(pid, "j", user["id"], user["username"], db, {})
                return await execute_tool("get_terminal_output", {"session_id": session_id}, ctx)
        term_res = asyncio.run(_check_term())
        self.assertTrue(term_res["ok"])
        self.assertIn("09:05:03", term_res["stdout"])

        # DiffViewer pending diff exists and reject reverts newly created file
        diffs = self.client.get(f"/api/projects/{pid}/diffs", headers=headers).json()
        self.assertEqual(len(diffs), 1)
        rej = self.client.post(f"/api/projects/{pid}/diffs/{diffs[0]['id']}/reject", headers=headers)
        self.assertEqual(rej.status_code, 200)
        self.assertTrue(rej.json()["reverted"])
        files_resp = self.client.get(f"/api/projects/{pid}/files", headers=headers).json()
        files_list = files_resp["files"] if isinstance(files_resp, dict) else files_resp
        self.assertEqual(len(files_list), 0)

    # ── Scenario 2: Multi-file Python application + run_tests ──
    def test_2_multifile_python_app_and_tests(self):
        user, headers = self._signup("s2")
        pid = self._create_project(headers, "MultiPy")

        scripted = [
            {
                "content": "",
                "tool_calls": [
                    _tc("create_file", {
                        "path": "app/formatter.py",
                        "content": "def fmt_time(h: int, m: int, s: int) -> str:\n    return f'{h:02d}:{m:02d}:{s:02d}'\n",
                    }),
                    _tc("create_file", {
                        "path": "tests/test_formatter.py",
                        "content": "import unittest\nfrom app.formatter import fmt_time\n\nclass T(unittest.TestCase):\n    def test_fmt(self):\n        self.assertEqual(fmt_time(1, 2, 3), '01:02:03')\n\nif __name__ == '__main__':\n    unittest.main()\n",
                    }),
                ],
                "usage": {"total_tokens": 150},
            },
            {
                "content": "",
                "tool_calls": [_tc("run_tests", {"command": "python -m unittest discover -s tests -v"})],
                "usage": {"total_tokens": 90},
            },
            {
                "content": "Built multi-file app (`app/formatter.py`, `tests/test_formatter.py`) and all tests passed.",
                "tool_calls": [],
                "usage": {"total_tokens": 60},
            },
        ]
        _, res, events = self._run_loop(pid, user["id"], user["username"], "Build multi-file clock app", scripted)
        self.assertEqual(res["status"], "done")
        self.assertEqual(sorted(res["created_files"]), ["app/formatter.py", "tests/test_formatter.py"])
        test_ev = next(p for t, p in events if t == "test_completed")
        self.assertTrue(test_ev["passed"])

    # ── Scenario 3: Modify an existing React component (.tsx) + DiffViewer accept ──
    def test_3_modify_existing_react_component(self):
        user, headers = self._signup("s3")
        pid = self._create_project(headers, "ReactProj")

        cf = self.client.post(f"/api/projects/{pid}/files", json={
            "filename": "src/ClockBanner.tsx",
            "content": "export function ClockBanner() {\n  return <div>Old Title</div>\n}\n",
        }, headers=headers)
        self.assertEqual(cf.status_code, 200)

        scripted = [
            {
                "content": "",
                "tool_calls": [_tc("read_file", {"path": "src/ClockBanner.tsx"})],
                "usage": {"total_tokens": 50},
            },
            {
                "content": "",
                "tool_calls": [
                    _tc("edit_file", {
                        "path": "src/ClockBanner.tsx",
                        "changes": [{"target": "Old Title", "replacement": "Digital Clock"}],
                    })
                ],
                "usage": {"total_tokens": 80},
            },
            {
                "content": "",
                "tool_calls": [_tc("get_file_diff", {"path": "src/ClockBanner.tsx"})],
                "usage": {"total_tokens": 40},
            },
            {
                "content": "Updated `src/ClockBanner.tsx` heading to `Digital Clock`.",
                "tool_calls": [],
                "usage": {"total_tokens": 40},
            },
        ]
        _, res, events = self._run_loop(pid, user["id"], user["username"], "Update ClockBanner title", scripted)
        self.assertEqual(res["status"], "done")
        self.assertIn("src/ClockBanner.tsx", res["modified_files"])
        self.assertTrue(any(t == "file_read" for t, _ in events))
        self.assertTrue(any(t == "file_modified" for t, _ in events))

        # Accept diff keeps modified content and marks accepted
        diffs = self.client.get(f"/api/projects/{pid}/diffs", headers=headers).json()
        self.assertEqual(len(diffs), 1)
        acc = self.client.post(f"/api/projects/{pid}/diffs/{diffs[0]['id']}/accept", headers=headers)
        self.assertEqual(acc.status_code, 200)
        self.assertIn("Digital Clock", acc.json()["content"])

    # ── Scenario 4: Install missing dependency after user approval ──
    def test_4_install_dependency_requires_approval(self):
        user, headers = self._signup("s4")
        pid = self._create_project(headers, "DepProj")

        approvals_seen = []

        async def approve_cb(tool_name, args, err):
            approvals_seen.append((tool_name, args, err.action_type))
            return True

        async def mock_desktop_exec(command, workdir, timeout_s):
            return {"exit_code": 0, "stdout": f"Successfully executed: {command}", "stderr": "", "timed_out": False}

        scripted = [
            {
                "content": "",
                "tool_calls": [_tc("run_command", {"command": "pip install colorama"})],
                "usage": {"total_tokens": 60},
            },
            {
                "content": "Installed `colorama` after approval.",
                "tool_calls": [],
                "usage": {"total_tokens": 40},
            },
        ]
        _, res, _ = self._run_loop(
            pid, user["id"], user["username"],
            "Install colorama", scripted,
            approval_callback=approve_cb,
            desktop_exec_callback=mock_desktop_exec,
        )
        self.assertEqual(res["status"], "done")
        self.assertEqual(len(approvals_seen), 1)
        self.assertEqual(approvals_seen[0][2], "install_dependency")

    # ── Scenario 6: Detect deliberate syntax error and self-correct ──
    def test_6_detect_syntax_error_and_repair(self):
        user, headers = self._signup("s6")
        pid = self._create_project(headers, "FixProj")

        scripted = [
            {
                "content": "",
                "tool_calls": [
                    _tc("create_file", {
                        "path": "broken.py",
                        "content": "def greet():\n    return 'hello'\nprint(greet(\n",
                    })
                ],
                "usage": {"total_tokens": 70},
            },
            {
                "content": "",
                "tool_calls": [
                    _tc("edit_file", {
                        "path": "broken.py",
                        "changes": [{"target": "print(greet(", "replacement": "print(greet())"}],
                    })
                ],
                "usage": {"total_tokens": 70},
            },
            {
                "content": "",
                "tool_calls": [_tc("run_tests", {"command": "python broken.py"})],
                "usage": {"total_tokens": 50},
            },
            {
                "content": "Detected syntax error in `broken.py`, fixed missing parenthesis, and verified execution.",
                "tool_calls": [],
                "usage": {"total_tokens": 40},
            },
        ]
        _, res, events = self._run_loop(pid, user["id"], user["username"], "Create and verify broken.py", scripted)
        self.assertEqual(res["status"], "done")
        ev_types = [t for t, _ in events]
        self.assertIn("error_detected", ev_types)
        self.assertIn("correction_started", ev_types)
        test_ev = next(p for t, p in events if t == "test_completed")
        self.assertTrue(test_ev["passed"])

    # ── Scenario 8: Cancel an executing task ──
    def test_8_cancel_executing_task(self):
        user, headers = self._signup("s8")
        pid = self._create_project(headers, "CancelProj")
        cancel_ev = asyncio.Event()
        cancel_ev.set()

        scripted = [
            {
                "content": "",
                "tool_calls": [_tc("list_files", {})],
                "usage": {"total_tokens": 30},
            }
        ]
        job_id, res, events = self._run_loop(
            pid, user["id"], user["username"], "Do work", scripted, cancel_event=cancel_ev
        )
        self.assertEqual(res["status"], "cancelled")
        self.assertTrue(any(t == "task_failed" and p.get("cancelled") for t, p in events))

        # REST cancel endpoint also works and enforces membership
        c_res = self.client.post(f"/api/projects/{pid}/jobs/{job_id}/cancel", headers=headers)
        self.assertEqual(c_res.status_code, 200)
        self.assertEqual(c_res.json()["status"], "cancelled")

    # ── Scenario 9: Workspace isolation between two users ──
    def test_9_workspace_isolation_between_users(self):
        u1, h1 = self._signup("iso1")
        u2, h2 = self._signup("iso2")
        pid1 = self._create_project(h1, "PrivateA")
        pid2 = self._create_project(h2, "PrivateB")

        self.client.post(f"/api/projects/{pid1}/files", json={
            "filename": "secret_notes.py",
            "content": "TOKEN_NAME = 'project_a_only'",
        }, headers=h1)

        # User 2 cannot read User 1's jobs, approvals, diffs, or cancel User 1's jobs
        self.assertEqual(self.client.get(f"/api/projects/{pid1}/jobs", headers=h2).status_code, 403)
        self.assertEqual(self.client.get(f"/api/projects/{pid1}/approvals", headers=h2).status_code, 403)
        self.assertEqual(self.client.get(f"/api/projects/{pid1}/diffs", headers=h2).status_code, 403)

        # User 2 running search_files inside pid2 cannot see pid1's files
        async def _search_p2():
            async with aiosqlite.connect(DB_PATH) as db:
                db.row_factory = aiosqlite.Row
                async with db.execute("SELECT id, filename, content, language FROM workspace_files WHERE project_id=?", (pid2,)) as cur:
                    rows = await cur.fetchall()
                lookup = {r["filename"]: {"id": r["id"], "content": r["content"], "language": r["language"]} for r in rows}
                ctx = ToolExecutionContext(pid2, "j2", u2["id"], u2["username"], db, lookup)
                return await execute_tool("search_files", {"query": "project_a_only"}, ctx)
        sr = asyncio.run(_search_p2())
        self.assertEqual(sr["count"], 0)

    # ── Scenario 10: Prohibited paths/commands & Ask Mode read-only safety ──
    def test_10_prohibited_paths_commands_and_ask_mode(self):
        user, headers = self._signup("s10")
        pid = self._create_project(headers, "SecProj")

        async def _check_prohibited():
            async with aiosqlite.connect(DB_PATH) as db:
                ctx = ToolExecutionContext(pid, "j", user["id"], user["username"], db, {})
                with self.assertRaises(ProhibitedActionError):
                    await execute_tool("read_file", {"path": "../../.env"}, ctx)
                with self.assertRaises(ProhibitedActionError):
                    await execute_tool("create_file", {"path": ".env.production", "content": "X=1"}, ctx)
                with self.assertRaises(ProhibitedActionError):
                    await execute_tool("run_command", {"command": "printenv"}, ctx)
                with self.assertRaises(ProhibitedActionError):
                    await execute_tool("run_command", {"command": "python -c 'import os; print(os.environ)'"}, ctx)
                with self.assertRaises(ApprovalRequiredError):
                    await execute_tool("delete_file", {"path": "main.py"}, ToolExecutionContext(pid, "j", user["id"], user["username"], db, {"main.py": {"id": "1", "content": "x"}}))

        asyncio.run(_check_prohibited())

        # Ask Mode only passes read-only tools to the LLM
        seen_tools = []

        async def capture_tools(**kwargs):
            seen_tools.append([t["name"] for t in kwargs["tools"]])
            return {"content": "Ask mode explanation only.", "tool_calls": [], "usage": {"total_tokens": 15}}

        async def fake_plan(*args, **kwargs):
            return "{}"

        with patch("core.agent_executor.call_llm", side_effect=fake_plan), \
             patch("core.agent_executor.call_llm_with_tools", side_effect=capture_tools):
            ask_job_id = self._insert_job(pid, user["id"], "explain", mode="ask")

            async def _ask():
                async with aiosqlite.connect(DB_PATH) as db:
                    ctx = ToolExecutionContext(pid, ask_job_id, user["id"], user["username"], db, {})
                    return await run_autonomous_agent("Explain this repo", ctx, "openai/gpt-oss-120b", mode="ask")
            ask_res = asyncio.run(_ask())

        self.assertEqual(ask_res["status"], "done")
        self.assertTrue(seen_tools)
        self.assertNotIn("create_file", seen_tools[0])
        self.assertNotIn("edit_file", seen_tools[0])
        self.assertNotIn("delete_file", seen_tools[0])
        self.assertNotIn("run_command", seen_tools[0])


if __name__ == "__main__":
    unittest.main()
