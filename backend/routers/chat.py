"""
routers/chat.py — WebSocket real-time chat + autonomous coding agent runner

Streams real-time agent lifecycle events:
  agent_thinking, plan_created, tool_call_started, file_read, file_created,
  file_modified, command_started, command_output, test_started, test_completed,
  error_detected, correction_started, task_completed, task_failed,
  approval_required, approval_resolved, terminal_exec_request
"""
import asyncio
import json
import uuid
from datetime import datetime
from typing import Any, Optional

import aiosqlite
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from core.agent_executor import (
    MEMORY_FILENAME,
    run_autonomous_agent,
    update_project_memory,
)
from core.agent_safety import ApprovalRequiredError, redact_sensitive_output
from core.agent_tools import ToolExecutionContext
from core.auth import decode_token
from core.database import DB_PATH

router = APIRouter()

MAX_FILE_SNIPPET = 6000


# ── Connection manager ─────────────────────────────────────────────────────────

class ConnectionManager:
    def __init__(self):
        self.rooms: dict[str, list] = {}

    async def connect(self, ws: WebSocket, project_id: str, user_id: str, username: str):
        await ws.accept()
        if project_id not in self.rooms:
            self.rooms[project_id] = []
        self.rooms[project_id].append((ws, user_id, username))

    def disconnect(self, ws: WebSocket, project_id: str):
        if project_id in self.rooms:
            self.rooms[project_id] = [(w, u, n) for w, u, n in self.rooms[project_id] if w != ws]

    async def broadcast(self, project_id: str, message: dict, exclude_ws=None):
        if project_id not in self.rooms:
            return
        dead = []
        for ws, uid, uname in self.rooms[project_id]:
            if ws == exclude_ws:
                continue
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws, project_id)

    async def broadcast_all(self, project_id: str, message: dict):
        await self.broadcast(project_id, message)

    async def send_to(self, ws: WebSocket, message: dict):
        try:
            await ws.send_json(message)
        except Exception:
            pass


manager = ConnectionManager()


# ── Active job, approval & desktop PTY future registry ────────────────────────

class AgentRuntimeRegistry:
    def __init__(self):
        self.jobs: dict[str, dict[str, Any]] = {}
        self.approval_futures: dict[str, asyncio.Future] = {}
        self.terminal_exec_futures: dict[str, asyncio.Future] = {}

    def register_job(self, job_id: str, project_id: str, user_id: str) -> asyncio.Event:
        cancel_event = asyncio.Event()
        self.jobs[job_id] = {
            "project_id": project_id,
            "user_id": user_id,
            "cancel_event": cancel_event,
            "task": None,
        }
        return cancel_event

    def set_task(self, job_id: str, task: asyncio.Task) -> None:
        if job_id in self.jobs:
            self.jobs[job_id]["task"] = task

    def cleanup_job(self, job_id: str) -> None:
        self.jobs.pop(job_id, None)

    def cancel_job(self, job_id: str, project_id: str) -> bool:
        entry = self.jobs.get(job_id)
        if not entry or entry["project_id"] != project_id:
            return False
        entry["cancel_event"].set()
        task = entry.get("task")
        if task and not task.done():
            task.cancel()
        return True

    def create_approval_future(self, approval_id: str) -> asyncio.Future:
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        self.approval_futures[approval_id] = fut
        return fut

    def resolve_approval(self, approval_id: str, approved: bool) -> bool:
        fut = self.approval_futures.pop(approval_id, None)
        if fut and not fut.done():
            fut.set_result(bool(approved))
            return True
        return False

    def create_terminal_future(self, exec_id: str) -> asyncio.Future:
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        self.terminal_exec_futures[exec_id] = fut
        return fut

    def resolve_terminal_exec(self, exec_id: str, result: dict[str, Any]) -> bool:
        fut = self.terminal_exec_futures.pop(exec_id, None)
        if fut and not fut.done():
            fut.set_result(result)
            return True
        return False


runtime_registry = AgentRuntimeRegistry()


# ── DB helpers ─────────────────────────────────────────────────────────────────

async def _save_message(project_id, author_id, author_name, content, is_agent=False, agent_model=None, triggered_by=None):
    msg_id = str(uuid.uuid4())
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO messages (id, project_id, author_id, author_name, content, is_agent, agent_model, triggered_by) VALUES (?,?,?,?,?,?,?,?)",
            (msg_id, project_id, author_id, author_name, content, is_agent, agent_model, triggered_by)
        )
        await db.commit()
    return msg_id


async def _get_thread_context(project_id: str, limit=20) -> list:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM messages WHERE project_id=? ORDER BY created_at DESC LIMIT ?",
            (project_id, limit)
        ) as cur:
            rows = await cur.fetchall()
    rows = list(reversed(rows))
    return [{"role": "assistant" if r["is_agent"] else "user", "content": f"[{r['author_name']}]: {r['content']}"} for r in rows]


async def _get_file_lookup(project_id: str) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, filename, content, language FROM workspace_files WHERE project_id=?",
            (project_id,)
        ) as cur:
            rows = await cur.fetchall()
    return {r["filename"]: {"id": r["id"], "content": r["content"], "language": r["language"]} for r in rows}


async def _get_project_memory(project_id: str) -> tuple[str, str | None]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, content FROM workspace_files WHERE project_id=? AND filename='YANTRIK_MEMORY.md'",
            (project_id,)
        ) as cur:
            row = await cur.fetchone()
    if not row:
        return "", None
    return row["content"] or "", row["id"]


async def _get_user_secrets_for_redaction(user_id: str) -> list[str]:
    secrets_list: list[str] = []
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT provider, key_value FROM user_api_keys WHERE user_id=?", (user_id,)) as cur:
            rows = await cur.fetchall()
    try:
        from core.encryption import decrypt
        for r in rows:
            if r["provider"] == "ollama_url":
                continue
            try:
                val = decrypt(r["key_value"])
                if val:
                    secrets_list.append(val)
            except Exception:
                pass
    except Exception:
        pass
    return secrets_list


async def _user_has_key_for_model(user_id: str, model_id: str) -> bool:
    from core.models import get_provider
    provider = get_provider(model_id)
    if provider == "ollama":
        return True
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT 1 FROM user_api_keys WHERE user_id=? AND provider=?",
            (user_id, provider)
        ) as cur:
            return bool(await cur.fetchone())


# ── Autonomous / Ask Mode Runner ──────────────────────────────────────────────

async def _run_autonomous_job(
    project_id: str,
    job_id: str,
    user_id: str,
    username: str,
    avatar_color: str,
    model: str,
    instruction: str,
    mode: str,
    websocket: WebSocket,
    client_context: dict[str, Any],
    cancel_event: asyncio.Event,
):
    try:
        file_lookup = await _get_file_lookup(project_id)
        thread_context = await _get_thread_context(project_id, limit=12)
        extra_secrets = await _get_user_secrets_for_redaction(user_id)

        async def emit_event(event_type: str, payload: dict[str, Any]) -> None:
            msg = {
                "type": event_type,
                "job_id": job_id,
                "project_id": project_id,
                "username": username,
                "mode": mode,
                "timestamp": datetime.utcnow().isoformat(),
                **payload,
            }
            await manager.broadcast_all(project_id, msg)

        desktop_exec_callback = None
        if client_context.get("is_desktop"):
            async def _desktop_exec(command: str, working_directory: str, timeout_seconds: int) -> dict[str, Any]:
                exec_id = f"exec_{uuid.uuid4().hex[:8]}"
                fut = runtime_registry.create_terminal_future(exec_id)
                await manager.send_to(websocket, {
                    "type": "terminal_exec_request",
                    "exec_id": exec_id,
                    "job_id": job_id,
                    "project_id": project_id,
                    "command": command,
                    "working_directory": working_directory,
                    "timeout_seconds": timeout_seconds,
                })
                try:
                    return await asyncio.wait_for(fut, timeout=timeout_seconds + 5)
                except asyncio.TimeoutError:
                    runtime_registry.terminal_exec_futures.pop(exec_id, None)
                    return {
                        "exit_code": 124,
                        "stdout": "",
                        "stderr": f"Desktop terminal command timed out after {timeout_seconds}s",
                        "timed_out": True,
                    }
            desktop_exec_callback = _desktop_exec

        async def approval_callback(tool_name: str, arguments: dict[str, Any], app_err: ApprovalRequiredError) -> bool:
            approval_id = f"appr_{uuid.uuid4().hex[:10]}"
            fut = runtime_registry.create_approval_future(approval_id)
            async with aiosqlite.connect(DB_PATH) as appr_db:
                await appr_db.execute(
                    """INSERT INTO agent_approvals
                       (id, job_id, project_id, user_id, action_type, tool_name, arguments_json, reason, risk_level, status)
                       VALUES (?,?,?,?,?,?,?,?,?,'pending')""",
                    (
                        approval_id,
                        job_id,
                        project_id,
                        user_id,
                        app_err.action_type,
                        tool_name,
                        json.dumps(arguments),
                        app_err.reason,
                        app_err.risk_level,
                    ),
                )
                await appr_db.commit()

            await emit_event("approval_required", {
                "approval_id": approval_id,
                "action_type": app_err.action_type,
                "tool": tool_name,
                "arguments": arguments,
                "reason": app_err.reason,
                "risk_level": app_err.risk_level,
            })

            try:
                approved = await asyncio.wait_for(fut, timeout=300)
            except asyncio.TimeoutError:
                runtime_registry.approval_futures.pop(approval_id, None)
                approved = False

            new_status = "approved" if approved else "rejected"
            async with aiosqlite.connect(DB_PATH) as appr_db:
                await appr_db.execute(
                    "UPDATE agent_approvals SET status=?, resolved_at=? WHERE id=?",
                    (new_status, datetime.utcnow().isoformat(), approval_id),
                )
                await appr_db.commit()

            await emit_event("approval_resolved", {
                "approval_id": approval_id,
                "status": new_status,
                "tool": tool_name,
            })
            return approved

        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            ctx = ToolExecutionContext(
                project_id=project_id,
                job_id=job_id,
                user_id=user_id,
                username=username,
                db=db,
                file_lookup=file_lookup,
                event_callback=emit_event,
                desktop_exec_callback=desktop_exec_callback,
                extra_secrets=extra_secrets,
            )

            result = await run_autonomous_agent(
                instruction=instruction,
                ctx=ctx,
                model=model,
                mode=mode,
                cancel_event=cancel_event,
                approval_callback=approval_callback,
                thread_context=thread_context,
            )

            if result.get("status") == "done" and (ctx.created_files or ctx.modified_files):
                try:
                    pseudo_results = [
                        {"action": "create_file", "target_file": f, "status": "done", "output": "Created by agent"}
                        for f in ctx.created_files
                    ] + [
                        {"action": "modify_file", "target_file": f, "status": "done", "output": "Modified by agent"}
                        for f in ctx.modified_files
                    ]
                    new_memory = await update_project_memory(
                        project_id=project_id,
                        goal=result.get("goal", instruction[:120]),
                        results=pseudo_results,
                        model=model,
                        user_id=user_id,
                        db=db,
                    )
                    await manager.broadcast_all(project_id, {
                        "type": "memory_update",
                        "content": new_memory,
                        "filename": MEMORY_FILENAME,
                        "timestamp": datetime.utcnow().isoformat(),
                    })
                except Exception:
                    pass

        summary = redact_sensitive_output(result.get("summary", ""), extra_secrets).strip()
        if summary and result.get("status") == "done":
            agent_name = f"{username}'s Agent"
            msg_id = await _save_message(
                project_id, None, agent_name, summary,
                is_agent=True, agent_model=model, triggered_by=user_id,
            )
            await manager.broadcast_all(project_id, {
                "type": "message",
                "id": msg_id,
                "author_name": agent_name,
                "avatar_color": avatar_color,
                "content": summary,
                "is_agent": True,
                "agent_model": model,
                "triggered_by": username,
                "mode": mode,
                "created_files": result.get("created_files", []),
                "modified_files": result.get("modified_files", []),
                "timestamp": datetime.utcnow().isoformat(),
            })
    except Exception as exc:
        await manager.broadcast_all(project_id, {
            "type": "task_failed",
            "job_id": job_id,
            "username": username,
            "reason": str(exc),
            "timestamp": datetime.utcnow().isoformat(),
        })
    finally:
        runtime_registry.cleanup_job(job_id)


# ── WebSocket endpoint ────────────────────────────────────────────────────────

@router.websocket("/ws/{project_id}")
async def websocket_endpoint(websocket: WebSocket, project_id: str):
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=4001)
        return
    try:
        payload = decode_token(token)
        user_id = payload["sub"]
    except Exception:
        await websocket.close(code=4001)
        return

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT u.username, u.avatar_color, pm.model FROM project_members pm JOIN users u ON u.id=pm.user_id WHERE pm.project_id=? AND pm.user_id=?",
            (project_id, user_id)
        ) as cur:
            member = await cur.fetchone()

    if not member:
        await websocket.close(code=4003)
        return

    username = member["username"]
    avatar_color = member["avatar_color"]
    model = member["model"]

    await manager.connect(websocket, project_id, user_id, username)
    await manager.broadcast_all(project_id, {
        "type": "system",
        "content": f"{username} joined the workspace",
        "timestamp": datetime.utcnow().isoformat(),
    })

    memory_content, _ = await _get_project_memory(project_id)
    if memory_content:
        await manager.send_to(websocket, {
            "type": "memory_update",
            "content": memory_content,
            "filename": MEMORY_FILENAME,
            "timestamp": datetime.utcnow().isoformat(),
        })

    try:
        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type", "message")

            # ── Regular chat or autonomous agent message ──────────
            if msg_type == "message":
                content = data.get("content", "").strip()[:4000]
                if not content:
                    continue

                mode = data.get("mode", "agent")
                if mode not in ("agent", "ask", "chat"):
                    mode = "agent"
                invoke_agent = bool(data.get("invoke_agent", False)) or ("@agent" in content.lower())
                clean_instruction = content.replace("@agent", "").strip() if content.lower().startswith("@agent") else content
                client_context = data.get("client_context") or {}

                msg_id = await _save_message(project_id, user_id, username, content)
                await manager.broadcast_all(project_id, {
                    "type": "message",
                    "id": msg_id,
                    "author_id": user_id,
                    "author_name": username,
                    "avatar_color": avatar_color,
                    "content": content,
                    "is_agent": False,
                    "timestamp": datetime.utcnow().isoformat(),
                })

                if invoke_agent and mode in ("agent", "ask"):
                    async with aiosqlite.connect(DB_PATH) as db:
                        db.row_factory = aiosqlite.Row
                        async with db.execute(
                            "SELECT model FROM project_members WHERE project_id=? AND user_id=?",
                            (project_id, user_id)
                        ) as cur:
                            fresh = await cur.fetchone()
                        current_model = fresh["model"] if fresh else model

                    has_key = await _user_has_key_for_model(user_id, current_model)
                    if not has_key:
                        from core.models import get_provider
                        provider = get_provider(current_model)
                        key_url = {
                            "groq":      "https://console.groq.com/keys",
                            "openai":    "https://platform.openai.com/api-keys",
                            "anthropic": "https://console.anthropic.com/settings/keys",
                            "google":    "https://aistudio.google.com/app/apikey",
                        }.get(provider, "your provider's dashboard")
                        await manager.send_to(websocket, {
                            "type": "agent_no_key",
                            "provider": provider,
                            "key_url": key_url,
                            "model": current_model,
                            "timestamp": datetime.utcnow().isoformat(),
                        })
                        continue

                    job_id = str(uuid.uuid4())
                    async with aiosqlite.connect(DB_PATH) as db:
                        await db.execute(
                            "INSERT INTO agent_jobs (id, project_id, triggered_by, instruction, model, mode, status) VALUES (?,?,?,?,?,?,'pending')",
                            (job_id, project_id, user_id, clean_instruction or content, current_model, mode)
                        )
                        await db.commit()

                    cancel_event = runtime_registry.register_job(job_id, project_id, user_id)
                    task = asyncio.create_task(_run_autonomous_job(
                        project_id=project_id,
                        job_id=job_id,
                        user_id=user_id,
                        username=username,
                        avatar_color=avatar_color,
                        model=current_model,
                        instruction=clean_instruction or content,
                        mode=mode,
                        websocket=websocket,
                        client_context=client_context,
                        cancel_event=cancel_event,
                    ))
                    runtime_registry.set_task(job_id, task)

            # ── Cancel running agent task ─────────────────────────
            elif msg_type == "cancel_agent_job":
                job_id = str(data.get("job_id", "")).strip()
                if job_id and runtime_registry.cancel_job(job_id, project_id):
                    async with aiosqlite.connect(DB_PATH) as db:
                        await db.execute(
                            "UPDATE agent_jobs SET status='cancelled', cancelled=1, completed_at=? WHERE id=? AND project_id=?",
                            (datetime.utcnow().isoformat(), job_id, project_id),
                        )
                        await db.commit()
                    await manager.broadcast_all(project_id, {
                        "type": "task_failed",
                        "job_id": job_id,
                        "username": username,
                        "reason": "Task cancelled by user",
                        "cancelled": True,
                        "timestamp": datetime.utcnow().isoformat(),
                    })

            # ── Approval response (Category B) ────────────────────
            elif msg_type == "agent_approval_response":
                approval_id = str(data.get("approval_id", "")).strip()
                approved = bool(data.get("approved", False))
                if approval_id:
                    runtime_registry.resolve_approval(approval_id, approved)

            # ── Desktop PTY command streaming & result ────────────
            elif msg_type == "terminal_exec_chunk":
                chunk = redact_sensitive_output(str(data.get("chunk", "")))
                if chunk:
                    await manager.broadcast_all(project_id, {
                        "type": "command_output",
                        "job_id": data.get("job_id"),
                        "exec_id": data.get("exec_id"),
                        "output": chunk[:2000],
                        "is_chunk": True,
                        "timestamp": datetime.utcnow().isoformat(),
                    })

            elif msg_type == "terminal_exec_result":
                exec_id = str(data.get("exec_id", "")).strip()
                if exec_id:
                    runtime_registry.resolve_terminal_exec(exec_id, {
                        "exit_code": int(data.get("exit_code", 1)),
                        "stdout": str(data.get("stdout", "")),
                        "stderr": str(data.get("stderr", "")),
                        "timed_out": bool(data.get("timed_out", False)),
                    })

            # ── Diff accepted/rejected notifications ──────────────
            elif msg_type == "diff_accepted":
                await manager.broadcast(project_id, {
                    "type": "file_accepted",
                    "diff_id": data.get("diff_id"),
                    "file_id": data.get("file_id"),
                    "filename": data.get("filename"),
                    "content": data.get("content"),
                    "timestamp": datetime.utcnow().isoformat(),
                }, exclude_ws=websocket)

            elif msg_type == "diff_rejected":
                await manager.broadcast(project_id, {
                    "type": "file_rejected",
                    "diff_id": data.get("diff_id"),
                    "filename": data.get("filename"),
                    "reverted": data.get("reverted", False),
                    "content": data.get("content", ""),
                    "timestamp": datetime.utcnow().isoformat(),
                }, exclude_ws=websocket)

    except WebSocketDisconnect:
        manager.disconnect(websocket, project_id)
        await manager.broadcast_all(project_id, {
            "type": "system",
            "content": f"{username} left the workspace",
            "timestamp": datetime.utcnow().isoformat(),
        })
    except (RuntimeError, Exception):
        manager.disconnect(websocket, project_id)
        try:
            await manager.broadcast_all(project_id, {
                "type": "system",
                "content": f"{username} left the workspace",
                "timestamp": datetime.utcnow().isoformat(),
            })
        except Exception:
            pass
        try:
            await websocket.close(code=1011)
        except Exception:
            pass
