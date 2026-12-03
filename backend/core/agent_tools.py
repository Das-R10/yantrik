"""
agent_tools.py — Structured, validated tool framework for the Yantrik autonomous coding agent.

Implements 11 workspace-scoped tools:
  1. list_files(path)
  2. read_file(path)
  3. create_file(path, content)
  4. edit_file(path, changes)
  5. delete_file(path)
  6. search_files(query, path)
  7. run_command(command, working_directory)
  8. get_terminal_output(session_id)
  9. inspect_project()
 10. run_tests(command)
 11. get_file_diff(path)
"""
from __future__ import annotations

import ast
import json
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Awaitable, Callable, Optional

from core.agent_safety import (
    ApprovalRequiredError,
    ProhibitedActionError,
    classify_command,
    classify_file_write,
    execute_controlled_command,
    redact_sensitive_output,
    sanitize_workspace_path,
)
from core.diff_engine import count_changes, generate_unified_diff, score_risk


# ── Terminal session buffer (scoped by project_id) ────────────────────────────

class TerminalSessionStore:
    """Stores recent command executions and output per project/session."""

    def __init__(self, max_sessions_per_project: int = 25):
        self._sessions: dict[str, dict[str, dict[str, Any]]] = {}
        self._max = max_sessions_per_project

    def create_session(self, project_id: str, command: str, working_directory: str = "") -> str:
        session_id = f"term_{uuid.uuid4().hex[:8]}"
        proj_map = self._sessions.setdefault(project_id, {})
        if len(proj_map) >= self._max:
            oldest = next(iter(proj_map))
            proj_map.pop(oldest, None)
        proj_map[session_id] = {
            "session_id": session_id,
            "command": command,
            "working_directory": working_directory,
            "status": "running",
            "exit_code": None,
            "stdout": "",
            "stderr": "",
            "executor": None,
            "started_at": datetime.utcnow().isoformat(),
            "completed_at": None,
        }
        return session_id

    def append_output(self, project_id: str, session_id: str, chunk: str, stream: str = "stdout") -> None:
        sess = self._sessions.get(project_id, {}).get(session_id)
        if not sess or not chunk:
            return
        sess[stream] = (sess[stream] + chunk)[-16000:]

    def complete_session(self, project_id: str, session_id: str, result: dict[str, Any]) -> None:
        sess = self._sessions.get(project_id, {}).get(session_id)
        if not sess:
            return
        sess["status"] = "timed_out" if result.get("timed_out") else ("done" if result.get("ok") else "error")
        sess["exit_code"] = result.get("exit_code")
        sess["stdout"] = result.get("stdout", "")
        sess["stderr"] = result.get("stderr", "")
        sess["executor"] = result.get("executor")
        sess["completed_at"] = datetime.utcnow().isoformat()

    def get_session(self, project_id: str, session_id: str) -> Optional[dict[str, Any]]:
        return self._sessions.get(project_id, {}).get(session_id)


terminal_sessions = TerminalSessionStore()


# ── Tool JSON schemas (OpenAI / Groq / Anthropic / Gemini compatible) ─────────

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "inspect_project",
        "description": "Inspect the project workspace summary: files, detected languages/frameworks, entrypoints, project memory, and pending diffs.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "list_files",
        "description": "List files in the project workspace, optionally filtered by a relative folder prefix.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Optional relative folder path (empty for project root)."},
            },
            "required": [],
        },
    },
    {
        "name": "read_file",
        "description": "Read the contents of a file in the project workspace.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative path of the file inside the workspace."},
            },
            "required": ["path"],
        },
    },
    {
        "name": "create_file",
        "description": "Create a new file (or write complete contents) in the project workspace.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative file path to create."},
                "content": {"type": "string", "description": "Complete file contents."},
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "edit_file",
        "description": (
            "Modify an existing workspace file. Prefer passing `changes` as a list of "
            "{target, replacement} search-and-replace blocks, or pass the full updated content string."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative path of the existing file."},
                "changes": {
                    "description": "Either a list of {target, replacement} objects or the complete updated file content string.",
                    "oneOf": [
                        {"type": "string"},
                        {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "target": {"type": "string"},
                                    "replacement": {"type": "string"},
                                },
                                "required": ["target", "replacement"],
                            },
                        },
                    ],
                },
            },
            "required": ["path", "changes"],
        },
    },
    {
        "name": "delete_file",
        "description": "Delete a file from the project workspace (requires user approval).",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative path of the file to delete."},
            },
            "required": ["path"],
        },
    },
    {
        "name": "search_files",
        "description": "Search workspace files for a text query or regex pattern.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search text or regex pattern."},
                "path": {"type": "string", "description": "Optional relative path prefix to restrict search."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "run_command",
        "description": "Execute a command inside the project workspace and capture output + session_id.",
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Command to execute."},
                "working_directory": {"type": "string", "description": "Optional relative working directory inside workspace."},
            },
            "required": ["command"],
        },
    },
    {
        "name": "get_terminal_output",
        "description": "Retrieve stored stdout/stderr and exit code for a command session_id.",
        "parameters": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string", "description": "Session ID returned by run_command or run_tests."},
            },
            "required": ["session_id"],
        },
    },
    {
        "name": "run_tests",
        "description": "Run workspace tests (e.g. pytest, unittest, npm test) and return pass/fail status and output.",
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Optional test command (auto-detected if omitted)."},
            },
            "required": [],
        },
    },
    {
        "name": "get_file_diff",
        "description": "Get the unified diff and risk score for a workspace file.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative path of the file."},
            },
            "required": ["path"],
        },
    },
]

VALID_TOOL_NAMES = {t["name"] for t in TOOL_DEFINITIONS}


def _detect_language(filename: str) -> str:
    ext_map = {
        ".py": "python", ".ts": "typescript", ".tsx": "typescript",
        ".js": "javascript", ".jsx": "javascript", ".html": "html",
        ".css": "css", ".json": "json", ".md": "markdown",
        ".sh": "bash", ".yaml": "yaml", ".yml": "yaml",
        ".sql": "sql", ".rs": "rust", ".go": "go", ".txt": "plaintext",
    }
    for ext, lang in ext_map.items():
        if filename.endswith(ext):
            return lang
    return "plaintext"


def _check_syntax(filename: str, content: str) -> Optional[str]:
    if filename.endswith(".py"):
        try:
            ast.parse(content)
            return None
        except SyntaxError as e:
            return f"SyntaxError at line {e.lineno}: {e.msg}"
    if filename.endswith(".json"):
        try:
            json.loads(content)
            return None
        except json.JSONDecodeError as e:
            return f"JSONDecodeError at line {e.lineno}: {e.msg}"
    return None


@dataclass
class ToolExecutionContext:
    project_id: str
    job_id: str
    user_id: str
    username: str
    db: Any
    file_lookup: dict[str, dict[str, Any]]
    event_callback: Optional[Callable[[str, dict[str, Any]], Awaitable[None]]] = None
    desktop_exec_callback: Optional[Callable[[str, str, int], Awaitable[dict[str, Any]]]] = None
    extra_secrets: list[str] = field(default_factory=list)
    approved_call_keys: set[str] = field(default_factory=set)
    created_files: list[str] = field(default_factory=list)
    modified_files: list[str] = field(default_factory=list)
    deleted_files: list[str] = field(default_factory=list)
    diff_ids: list[str] = field(default_factory=list)

    def approval_key(self, tool_name: str, arguments: dict[str, Any]) -> str:
        return f"{tool_name}:{json.dumps(arguments, sort_keys=True)}"

    def is_approved(self, tool_name: str, arguments: dict[str, Any]) -> bool:
        return self.approval_key(tool_name, arguments) in self.approved_call_keys

    def grant_approval(self, tool_name: str, arguments: dict[str, Any]) -> None:
        self.approved_call_keys.add(self.approval_key(tool_name, arguments))

    async def emit(self, event_type: str, payload: dict[str, Any]) -> None:
        if self.event_callback:
            await self.event_callback(event_type, payload)


async def _save_file_version(db, file_id: str, project_id: str, content: str, saved_by: str, message: str) -> None:
    await db.execute(
        "INSERT INTO file_versions (id, file_id, project_id, content, saved_by, message) VALUES (?,?,?,?,?,?)",
        (str(uuid.uuid4()), file_id, project_id, content, saved_by, message),
    )


async def _upsert_workspace_file_with_diff(
    ctx: ToolExecutionContext,
    path: str,
    new_content: str,
    is_new: bool,
    reason: str,
) -> dict[str, Any]:
    existing = ctx.file_lookup.get(path)
    old_content = existing["content"] if existing else ""
    file_id = existing["id"] if existing and existing.get("id") else str(uuid.uuid4())
    lang = _detect_language(path)
    now = datetime.utcnow().isoformat()

    diff_text = generate_unified_diff(path, old_content, new_content)
    added, removed = count_changes(diff_text)
    risk = score_risk(diff_text)
    diff_id = str(uuid.uuid4())

    if existing and existing.get("id"):
        await _save_file_version(ctx.db, file_id, ctx.project_id, old_content, "agent", f"Before agent edit: {path}")
        await ctx.db.execute(
            "UPDATE workspace_files SET content=?, updated_at=? WHERE id=? AND project_id=?",
            (new_content, now, file_id, ctx.project_id),
        )
    else:
        await ctx.db.execute(
            "INSERT INTO workspace_files (id, project_id, filename, content, language, created_by) VALUES (?,?,?,?,?,?)",
            (file_id, ctx.project_id, path, new_content, lang, "agent"),
        )
        await _save_file_version(ctx.db, file_id, ctx.project_id, new_content, "agent", "Created by agent")

    await ctx.db.execute(
        """INSERT INTO pending_diffs
           (id, job_id, project_id, file_id, filename, old_content, new_content,
            diff_text, lines_added, lines_removed, risk_level, status, applied_live)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,'pending',1)""",
        (diff_id, ctx.job_id, ctx.project_id, file_id, path, old_content, new_content, diff_text, added, removed, risk),
    )
    await ctx.db.commit()

    ctx.file_lookup[path] = {"id": file_id, "content": new_content, "language": lang}
    ctx.diff_ids.append(diff_id)
    if is_new:
        if path not in ctx.created_files:
            ctx.created_files.append(path)
    else:
        if path not in ctx.modified_files:
            ctx.modified_files.append(path)

    return {
        "file_id": file_id,
        "diff_id": diff_id,
        "lines_added": added,
        "lines_removed": removed,
        "risk_level": risk,
        "diff_text": diff_text,
        "language": lang,
        "reason": reason,
    }


def _apply_edit_changes(old_content: str, changes: Any) -> str:
    if isinstance(changes, str):
        stripped = changes.lstrip()
        if stripped.startswith("["):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, list):
                    changes = parsed
            except Exception:
                pass
    if isinstance(changes, str):
        return changes
    if isinstance(changes, list):
        updated = old_content
        for idx, patch in enumerate(changes):
            if not isinstance(patch, dict) or "target" not in patch or "replacement" not in patch:
                raise ValueError(f"Edit patch #{idx + 1} must include 'target' and 'replacement'")
            target = str(patch["target"])
            replacement = str(patch["replacement"])
            if not target:
                raise ValueError(f"Edit patch #{idx + 1} has empty target")
            if target not in updated:
                raise ValueError(f"Target block not found in file for patch #{idx + 1}: {target[:80]!r}")
            updated = updated.replace(target, replacement, 1)
        return updated
    raise ValueError("'changes' must be a string or a list of {target, replacement} objects")


def _detect_test_command(file_lookup: dict[str, dict[str, Any]]) -> str:
    files = list(file_lookup.keys())
    if "package.json" in file_lookup:
        try:
            pkg = json.loads(file_lookup["package.json"]["content"] or "{}")
            if pkg.get("scripts", {}).get("test"):
                return "npm test"
        except Exception:
            pass
    if any(f.endswith("_test.py") or os.path.basename(f).startswith("test_") for f in files):
        return "python -m unittest discover -v"
    py_files = [f for f in files if f.endswith(".py") and not f.startswith("YANTRIK_MEMORY")]
    if py_files:
        return f"python -m py_compile {py_files[0]}"
    return ""


async def execute_tool(name: str, arguments: Any, ctx: ToolExecutionContext) -> dict[str, Any]:
    """
    Validate and execute one of the 11 structured workspace tools.
    Raises ProhibitedActionError for Category C violations and ApprovalRequiredError for Category B.
    """
    if name not in VALID_TOOL_NAMES:
        return {"ok": False, "error": f"Unknown tool: {name}"}
    if not isinstance(arguments, dict):
        return {"ok": False, "error": f"Tool '{name}' arguments must be a JSON object"}

    # ── 1. inspect_project ────────────────────────────────────────
    if name == "inspect_project":
        files = sorted(ctx.file_lookup.keys())
        langs: dict[str, int] = {}
        total_bytes = 0
        for fname, info in ctx.file_lookup.items():
            lang = info.get("language") or _detect_language(fname)
            langs[lang] = langs.get(lang, 0) + 1
            total_bytes += len((info.get("content") or "").encode("utf-8"))
        frameworks = []
        if "requirements.txt" in ctx.file_lookup:
            frameworks.append("python/requirements.txt")
        if "package.json" in ctx.file_lookup:
            frameworks.append("node/package.json")
        memory = ctx.file_lookup.get("YANTRIK_MEMORY.md", {}).get("content", "")
        return {
            "ok": True,
            "file_count": len(files),
            "files": files[:100],
            "languages": langs,
            "total_bytes": total_bytes,
            "detected_manifests": frameworks,
            "has_memory": bool(memory),
            "memory_preview": memory[:600],
        }

    # ── 2. list_files ─────────────────────────────────────────────
    if name == "list_files":
        prefix = sanitize_workspace_path(str(arguments.get("path", "")), allow_empty=True)
        matched = []
        for fname in sorted(ctx.file_lookup.keys()):
            if not prefix or fname == prefix or fname.startswith(prefix + "/"):
                info = ctx.file_lookup[fname]
                content = info.get("content") or ""
                matched.append({
                    "path": fname,
                    "language": info.get("language") or _detect_language(fname),
                    "lines": len(content.splitlines()),
                    "bytes": len(content.encode("utf-8")),
                })
        return {"ok": True, "path": prefix or ".", "files": matched, "count": len(matched)}

    # ── 3. read_file ──────────────────────────────────────────────
    if name == "read_file":
        path = sanitize_workspace_path(str(arguments.get("path", "")))
        info = ctx.file_lookup.get(path)
        if not info:
            return {"ok": False, "error": f"File not found: {path}"}
        content = redact_sensitive_output(info.get("content") or "", ctx.extra_secrets)
        await ctx.emit("file_read", {"path": path, "lines": len(content.splitlines())})
        truncated = len(content) > 12000
        return {
            "ok": True,
            "path": path,
            "language": info.get("language") or _detect_language(path),
            "content": content[:12000],
            "truncated": truncated,
            "total_lines": len(content.splitlines()),
        }

    # ── 4. create_file ────────────────────────────────────────────
    if name == "create_file":
        path = sanitize_workspace_path(str(arguments.get("path", "")))
        content = str(arguments.get("content", ""))
        existing = ctx.file_lookup.get(path)
        existing_content = existing.get("content") if existing else None
        diff_preview = generate_unified_diff(path, existing_content or "", content)
        added, removed = count_changes(diff_preview)
        decision = classify_file_write(path, existing_content, content, added + removed)
        if decision.category == "B" and not ctx.is_approved(name, arguments):
            raise ApprovalRequiredError(decision.action_type, decision.reason, decision.risk_level)

        meta = await _upsert_workspace_file_with_diff(
            ctx, path, content, is_new=(existing is None), reason="Created by autonomous agent"
        )
        syntax_err = _check_syntax(path, content)
        event_name = "file_created" if existing is None else "file_modified"
        await ctx.emit(event_name, {
            "path": path,
            "file_id": meta["file_id"],
            "diff_id": meta["diff_id"],
            "content": content,
            "language": meta["language"],
            "lines_added": meta["lines_added"],
            "lines_removed": meta["lines_removed"],
            "risk_level": meta["risk_level"],
            "syntax_error": syntax_err,
        })
        if syntax_err:
            await ctx.emit("error_detected", {"path": path, "error": syntax_err})
        return {
            "ok": True,
            "path": path,
            "file_id": meta["file_id"],
            "diff_id": meta["diff_id"],
            "lines_added": meta["lines_added"],
            "lines_removed": meta["lines_removed"],
            "syntax_error": syntax_err,
        }

    # ── 5. edit_file ──────────────────────────────────────────────
    if name == "edit_file":
        path = sanitize_workspace_path(str(arguments.get("path", "")))
        info = ctx.file_lookup.get(path)
        if not info:
            return {"ok": False, "error": f"File not found: {path}. Use create_file for new files."}
        old_content = info.get("content") or ""
        try:
            new_content = _apply_edit_changes(old_content, arguments.get("changes"))
        except ValueError as ve:
            return {"ok": False, "error": str(ve)}

        if new_content == old_content:
            return {"ok": True, "path": path, "unchanged": True, "message": "No changes required."}

        diff_preview = generate_unified_diff(path, old_content, new_content)
        added, removed = count_changes(diff_preview)
        decision = classify_file_write(path, old_content, new_content, added + removed)
        if decision.category == "B" and not ctx.is_approved(name, arguments):
            raise ApprovalRequiredError(decision.action_type, decision.reason, decision.risk_level)

        meta = await _upsert_workspace_file_with_diff(
            ctx, path, new_content, is_new=False, reason="Edited by autonomous agent"
        )
        syntax_err = _check_syntax(path, new_content)
        await ctx.emit("file_modified", {
            "path": path,
            "file_id": meta["file_id"],
            "diff_id": meta["diff_id"],
            "content": new_content,
            "language": meta["language"],
            "lines_added": meta["lines_added"],
            "lines_removed": meta["lines_removed"],
            "risk_level": meta["risk_level"],
            "syntax_error": syntax_err,
        })
        if syntax_err:
            await ctx.emit("error_detected", {"path": path, "error": syntax_err})
        return {
            "ok": True,
            "path": path,
            "file_id": meta["file_id"],
            "diff_id": meta["diff_id"],
            "lines_added": meta["lines_added"],
            "lines_removed": meta["lines_removed"],
            "syntax_error": syntax_err,
        }

    # ── 6. delete_file ────────────────────────────────────────────
    if name == "delete_file":
        path = sanitize_workspace_path(str(arguments.get("path", "")))
        info = ctx.file_lookup.get(path)
        if not info:
            return {"ok": False, "error": f"File not found: {path}"}
        if not ctx.is_approved(name, arguments):
            raise ApprovalRequiredError(
                "delete_file",
                f"Deleting workspace file `{path}` requires user approval.",
                "high",
            )
        file_id = info.get("id")
        if file_id:
            await _save_file_version(
                ctx.db, file_id, ctx.project_id, info.get("content") or "", "agent", f"Before delete: {path}"
            )
            await ctx.db.execute(
                "DELETE FROM workspace_files WHERE id=? AND project_id=?",
                (file_id, ctx.project_id),
            )
            await ctx.db.commit()
        ctx.file_lookup.pop(path, None)
        if path not in ctx.deleted_files:
            ctx.deleted_files.append(path)
        await ctx.emit("file_modified", {
            "path": path,
            "deleted": True,
            "file_id": file_id,
        })
        return {"ok": True, "path": path, "deleted": True}

    # ── 7. search_files ───────────────────────────────────────────
    if name == "search_files":
        query = str(arguments.get("query", "")).strip()
        if not query:
            return {"ok": False, "error": "Search query cannot be empty"}
        prefix = sanitize_workspace_path(str(arguments.get("path", "")), allow_empty=True)
        matches = []
        try:
            rx = re.compile(query, re.IGNORECASE)
        except re.error:
            rx = re.compile(re.escape(query), re.IGNORECASE)
        for fname in sorted(ctx.file_lookup.keys()):
            if prefix and not (fname == prefix or fname.startswith(prefix + "/")):
                continue
            content = ctx.file_lookup[fname].get("content") or ""
            for lineno, line in enumerate(content.splitlines(), 1):
                if rx.search(line):
                    matches.append({
                        "path": fname,
                        "line": lineno,
                        "snippet": redact_sensitive_output(line.strip()[:200], ctx.extra_secrets),
                    })
                    if len(matches) >= 50:
                        break
            if len(matches) >= 50:
                break
        return {"ok": True, "query": query, "matches": matches, "count": len(matches)}

    # ── 8. run_command ────────────────────────────────────────────
    if name == "run_command":
        command = str(arguments.get("command", "")).strip()
        workdir = str(arguments.get("working_directory", "")).strip()
        decision = classify_command(command, is_test_tool=False)
        if decision.category == "B" and not ctx.is_approved(name, arguments):
            raise ApprovalRequiredError(decision.action_type, decision.reason, decision.risk_level)

        session_id = terminal_sessions.create_session(ctx.project_id, command, workdir)
        await ctx.emit("command_started", {
            "session_id": session_id,
            "command": command,
            "working_directory": workdir or ".",
        })
        res = await execute_controlled_command(
            command=command,
            file_lookup=ctx.file_lookup,
            working_directory=workdir,
            timeout_seconds=75 if decision.action_type == "install_dependency" else 45,
            desktop_exec_callback=ctx.desktop_exec_callback,
            extra_secrets=ctx.extra_secrets,
            project_id=ctx.project_id,
        )
        terminal_sessions.complete_session(ctx.project_id, session_id, res)

        # Sync any files created/updated on disk by the command (e.g. package.json) back to DB
        for up_path, up_content in (res.get("updated_files") or {}).items():
            if os.path.basename(up_path) in ("package-lock.json", "yarn.lock", "pnpm-lock.yaml"):
                continue
            if len(up_content) > 65536:
                continue
            is_new_up = up_path not in ctx.file_lookup
            meta_up = await _upsert_workspace_file_with_diff(
                ctx, up_path, up_content, is_new=is_new_up, reason=f"Generated by command: {command}"
            )
            await ctx.emit("file_created" if is_new_up else "file_modified", {
                "path": up_path,
                "file_id": meta_up["file_id"],
                "diff_id": meta_up["diff_id"],
                "content": up_content,
                "language": meta_up["language"],
                "lines_added": meta_up["lines_added"],
                "lines_removed": meta_up["lines_removed"],
                "risk_level": meta_up["risk_level"],
            })

        combined = "\n".join(part for part in (res.get("stdout", ""), res.get("stderr", "")) if part).strip()
        await ctx.emit("command_output", {
            "session_id": session_id,
            "command": command,
            "exit_code": res["exit_code"],
            "output": combined[:4000],
            "executor": res.get("executor"),
            "ok": res["ok"],
        })
        if not res["ok"]:
            await ctx.emit("error_detected", {
                "command": command,
                "error": (res.get("stderr") or res.get("stdout") or f"Exit code {res['exit_code']}")[:1000],
            })
        return {
            "ok": res["ok"],
            "session_id": session_id,
            "exit_code": res["exit_code"],
            "stdout": res["stdout"],
            "stderr": res["stderr"],
            "executor": res.get("executor"),
            "timed_out": res.get("timed_out", False),
        }

    # ── 9. get_terminal_output ────────────────────────────────────
    if name == "get_terminal_output":
        session_id = str(arguments.get("session_id", "")).strip()
        if not session_id:
            return {"ok": False, "error": "session_id is required"}
        sess = terminal_sessions.get_session(ctx.project_id, session_id)
        if not sess:
            return {"ok": False, "error": f"Terminal session not found in this project: {session_id}"}
        return {"ok": True, **sess}

    # ── 10. run_tests ─────────────────────────────────────────────
    if name == "run_tests":
        command = str(arguments.get("command", "")).strip() or _detect_test_command(ctx.file_lookup)
        if not command:
            return {"ok": False, "error": "No test files or runnable files detected in workspace."}
        decision = classify_command(command, is_test_tool=True)
        if decision.category == "B" and not ctx.is_approved(name, arguments):
            raise ApprovalRequiredError(decision.action_type, decision.reason, decision.risk_level)

        session_id = terminal_sessions.create_session(ctx.project_id, command, ".")
        await ctx.emit("test_started", {"session_id": session_id, "command": command})
        res = await execute_controlled_command(
            command=command,
            file_lookup=ctx.file_lookup,
            working_directory="",
            timeout_seconds=45,
            desktop_exec_callback=ctx.desktop_exec_callback,
            extra_secrets=ctx.extra_secrets,
            project_id=ctx.project_id,
        )
        terminal_sessions.complete_session(ctx.project_id, session_id, res)
        combined = "\n".join(part for part in (res.get("stdout", ""), res.get("stderr", "")) if part).strip()
        await ctx.emit("test_completed", {
            "session_id": session_id,
            "command": command,
            "passed": res["ok"],
            "exit_code": res["exit_code"],
            "output": combined[:4000],
            "executor": res.get("executor"),
        })
        if not res["ok"]:
            await ctx.emit("error_detected", {
                "command": command,
                "error": (res.get("stderr") or res.get("stdout") or f"Tests exited with {res['exit_code']}")[:1000],
            })
        return {
            "ok": res["ok"],
            "passed": res["ok"],
            "session_id": session_id,
            "command": command,
            "exit_code": res["exit_code"],
            "stdout": res["stdout"],
            "stderr": res["stderr"],
            "executor": res.get("executor"),
        }

    # ── 11. get_file_diff ─────────────────────────────────────────
    if name == "get_file_diff":
        path = sanitize_workspace_path(str(arguments.get("path", "")))
        async with ctx.db.execute(
            "SELECT id, diff_text, lines_added, lines_removed, risk_level, status FROM pending_diffs WHERE project_id=? AND filename=? ORDER BY created_at DESC LIMIT 1",
            (ctx.project_id, path),
        ) as cur:
            row = await cur.fetchone()
        if row:
            return {"ok": True, "path": path, **dict(row)}
        info = ctx.file_lookup.get(path)
        if not info:
            return {"ok": False, "error": f"File not found: {path}"}
        return {
            "ok": True,
            "path": path,
            "diff_text": "",
            "lines_added": 0,
            "lines_removed": 0,
            "risk_level": "low",
            "status": "clean",
        }

    return {"ok": False, "error": f"Unhandled tool: {name}"}
