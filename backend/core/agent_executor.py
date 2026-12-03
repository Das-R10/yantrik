"""
agent_executor.py — Plan → Execute engine for Yantrik IDE
Routes to any LLM provider via core/llm.py (Groq / OpenAI / Anthropic / Google / Ollama).

Flow:
  1. generate_plan()     — LLM produces structured JSON plan
  2. execute_plan()      — runs each step, generates diffs, stores pending_diffs
  3. Caller broadcasts   — WebSocket events to all room members
"""
import re
import ast
import asyncio
import json
import uuid
from typing import Any, Awaitable, Callable, Optional
from datetime import datetime
from core.llm import call_llm, call_llm_with_tools
from core.diff_engine import generate_unified_diff, score_risk, count_changes
from core.agent_safety import ApprovalRequiredError, ProhibitedActionError, redact_sensitive_output
from core.agent_tools import (
    TOOL_DEFINITIONS,
    ToolExecutionContext,
    execute_tool,
)

VALID_ACTIONS = {"create_file", "modify_file", "explain"}
MAX_FILE_CHARS = 8000
MEMORY_FILENAME = "YANTRIK_MEMORY.md"


MEMORY_UPDATE_SYSTEM = """You maintain a compact project memory file for a coding project.
Update it based on what the agent just did.

Rules:
- Return ONLY the updated memory text. No markdown fences. No explanation.
- Never use ##, **, or timestamps.
- Completed items are numbered sequentially (continue from existing highest number).
- Merge related items — do not duplicate.
- Keep each line short. Every word costs tokens.
- Sections: Goal, Stack, Completed, In Progress, Architecture Decisions, Known Issues
- If a section has nothing, omit it entirely."""


async def get_project_memory(project_id: str, db) -> tuple[str, str | None]:
    """Returns (memory_content, file_id). file_id is None if file doesn't exist yet."""
    async with db.execute(
        "SELECT id, content FROM workspace_files WHERE project_id=? AND filename=?",
        (project_id, MEMORY_FILENAME)
    ) as cur:
        row = await cur.fetchone()
    if not row:
        return "", None
    return row["content"] or "", row["id"]


async def update_project_memory(
    project_id: str,
    goal: str,
    results: list[dict],
    model: str,
    user_id: str,
    db,
) -> str:
    """
    After a job completes, LLM merges what was done into YANTRIK_MEMORY.md.
    Writes the updated file back to workspace_files.
    Returns the new memory content.
    """
    db.row_factory = __import__('aiosqlite').Row
    old_memory, file_id = await get_project_memory(project_id, db)

    # Build a compact summary of what was done
    done_lines = []
    for r in results:
        if r["status"] in ("done", "pending_review"):
            done_lines.append(f"- {r['action']} {r['target_file']}: {r.get('output', '')[:120]}")
    done_summary = "\n".join(done_lines) if done_lines else "- No file changes."

    user_prompt = (
        f"Existing memory:\n{old_memory}\n\n"
        f"Agent just completed goal: {goal}\n"
        f"Steps done:\n{done_summary}\n\n"
        f"Return the updated memory file."
    )

    new_memory = await call_llm(
        model_id=model,
        messages=[{"role": "user", "content": user_prompt}],
        system=MEMORY_UPDATE_SYSTEM,
        user_id=user_id,
        max_tokens=600,
        temperature=0.1,
    )
    new_memory = new_memory.strip()

    # Upsert into workspace_files
    if file_id:
        await db.execute(
            "UPDATE workspace_files SET content=?, updated_at=? WHERE id=?",
            (new_memory, datetime.utcnow().isoformat(), file_id)
        )
    else:
        import uuid as _uuid
        new_id = str(_uuid.uuid4())
        await db.execute(
            "INSERT INTO workspace_files (id, project_id, filename, content, language) VALUES (?,?,?,?,?)",
            (new_id, project_id, MEMORY_FILENAME, new_memory, "markdown")
        )
    await db.commit()
    return new_memory


PLAN_SYSTEM = """You are an AI coding agent inside a collaborative IDE called Yantrik.
Given a user instruction, produce a complete JSON execution plan.

Rules:
- Return ONLY valid JSON. No markdown. No explanation.
- Valid actions: "create_file", "modify_file", "explain"
- For full project generation, create ALL necessary files (main file, config,
  helpers, README, requirements.txt etc.) as separate steps.
- Each step creates or modifies exactly ONE file.
- Steps run in order — later steps can depend on files created in earlier steps.
- Write complete, production-ready file contents in the instruction field.
  Be specific about imports, function signatures, and how files relate to each other.
- For "create_file", describe the COMPLETE file content in the instruction.
- target_file MUST be an existing filename for modify_file/explain.
- For create_file, target_file is the new filename to create.
- ALWAYS use folder/path structure for multi-file projects. Examples:
    backend/main.py, backend/models.py, backend/routes.py
    frontend/src/App.tsx, frontend/src/components/Button.tsx
    frontend/public/index.html
- For a full-stack app, always separate backend and frontend into folders.
- For a Flask/FastAPI app: put all Python files under backend/
- For a React app: use frontend/src/ for components, frontend/public/ for static
- target_file MUST include the full relative path with folders.
    CORRECT:   "target_file": "backend/routes.py"
    INCORRECT: "target_file": "routes.py"
- Never create all files at the root level unless it's a single-file script.

JSON format:
{
  "goal": "Create a Flask + React todo app",
  "steps": [
    {
      "step_number": 1,
      "action": "create_file",
      "target_file": "backend/main.py",
      "instruction": "Flask app entry point. Import routes from backend/routes.py"
    },
    {
      "step_number": 2,
      "action": "create_file",
      "target_file": "backend/models.py",
      "instruction": "SQLAlchemy Todo model with id, title, done fields"
    },
    {
      "step_number": 3,
      "action": "create_file",
      "target_file": "backend/routes.py",
      "instruction": "CRUD routes for Todo. Import model from backend/models.py"
    },
    {
      "step_number": 4,
      "action": "create_file",
      "target_file": "frontend/src/App.tsx",
      "instruction": "React app that fetches todos from backend API at localhost:5000"
    },
    {
      "step_number": 5,
      "action": "create_file",
      "target_file": "frontend/public/index.html",
      "instruction": "HTML entry point loading the React bundle"
    },
    {
      "step_number": 6,
      "action": "create_file",
      "target_file": "requirements.txt",
      "instruction": "Flask, flask-cors, sqlalchemy only"
    }
  ]
}"""


async def generate_plan(
    instruction: str,
    file_list: list[str],
    model: str,
    user_id: str,
    context_snippets: str = "",
    project_memory: str = "",
    target_file_content: str = "",
    max_retries: int = 3
) -> dict:
    """
    Returns a validated plan dict.
    Raises ValueError if all retries fail.

    Context priority (token-efficient):
      1. project_memory   — full YANTRIK_MEMORY.md (~300 tokens)
      2. target file      — full content of the file being touched
      3. other files      — names only
    """
    files_str = "\n".join(f"  - {f}" for f in file_list) if file_list else "  (no files yet)"

    parts = []
    if project_memory:
        parts.append(f"Project memory:\n{project_memory}")
    if target_file_content:
        parts.append(f"Target file content:\n{target_file_content}")
    parts.append(f"All workspace files:\n{files_str}")
    is_new_project = len(file_list) <= 1  # only YANTRIK_MEMORY.md or empty

    if is_new_project:
        project_hint = (
            "\nThis is a new project with no files yet. "
            "Use proper folder structure — do NOT create all files at root level."
        )
    else:
        # Show existing folder structure so agent continues the pattern
        folders = set()
        for f in file_list:
            if '/' in f:
                folders.add(f.split('/')[0])
        if folders:
            project_hint = f"\nExisting top-level folders: {', '.join(sorted(folders))}. Continue this structure."
        else:
            project_hint = ""

    parts.append(f"User instruction:\n{instruction}{project_hint}")

    base_prompt = "\n\n".join(parts)

    last_error = None
    for attempt in range(1, max_retries + 1):
        user_prompt = base_prompt
        if attempt > 1:
            user_prompt += f"\n\nAttempt {attempt} — previous parse error: {last_error}\nReturn ONLY valid JSON."

        try:
            raw = await call_llm(
                model_id=model,
                messages=[{"role": "user", "content": user_prompt}],
                system=PLAN_SYSTEM,
                user_id=user_id,
                max_tokens=4096,
                temperature=0.2,
            )
            raw = re.sub(r"```(?:json)?\n?", "", raw).replace("```", "").strip()
            plan = json.loads(raw)
            assert "goal"  in plan and isinstance(plan["goal"], str)
            assert "steps" in plan and isinstance(plan["steps"], list)
            for s in plan["steps"]:
                s["action"] = s.get("action", "").lower().strip()
                if s["action"] not in VALID_ACTIONS:
                    s["action"] = "explain"
            return plan
        except Exception as e:
            last_error = str(e)

    raise ValueError(f"Plan generation failed after {max_retries} attempts: {last_error}")


def _detect_language(filename: str) -> str:
    ext_map = {
        ".py": "python", ".ts": "typescript", ".tsx": "typescript",
        ".js": "javascript", ".jsx": "javascript", ".html": "html",
        ".css": "css", ".json": "json", ".md": "markdown",
        ".sh": "bash", ".yaml": "yaml", ".yml": "yaml",
        ".sql": "sql", ".rs": "rust", ".go": "go",
    }
    for ext, lang in ext_map.items():
        if filename.endswith(ext):
            return lang
    return "plaintext"


def _strip_markdown_fences(raw: str) -> str:
    raw = re.sub(r"```[\w]*\n?", "", raw)
    raw = raw.replace("```", "").strip()
    return raw


async def _generate_code(
    action: str,
    target_file: str,
    instruction: str,
    existing_content: str,
    model: str,
    user_id: str,
    created_files_context: dict[str, str] | None = None,
) -> str:
    lang = _detect_language(target_file)

    # Build context from already-created files in this job
    context_str = ""
    if created_files_context:
        snippets = []
        for fname, fcontent in list(created_files_context.items())[:5]:
            snippets.append(f"### {fname} (already created)\n{fcontent[:600]}")
        context_str = "\n\nOther files already created in this job:\n" + "\n\n".join(snippets)

    if action == "create_file":
        system = (
            f"You are an expert {lang} developer creating a file at path: {target_file}\n"
            f"Use the full path when writing import statements relative to project root.\n"
            f"For example, if this file is at backend/routes.py and it needs to import "
            f"from backend/models.py, use: from models import Todo (since they share the same folder).\n"
            f"Return ONLY valid {lang} code. No markdown fences. No explanations."
        )
        user   = f"File path: {target_file}\n\nInstruction:\n{instruction}{context_str}"
    else:
        truncated = existing_content[:MAX_FILE_CHARS]
        if len(existing_content) > MAX_FILE_CHARS:
            truncated += "\n\n# ... [file truncated — preserve all code below this point] ..."
        system = f"You are an expert {lang} developer. Modify the file as instructed. Return ONLY the complete updated file. No markdown fences. No explanations."
        user   = f"Filename: {target_file}\n\nCurrent content:\n{truncated}\n\nInstruction:\n{instruction}{context_str}"

    raw = await call_llm(
        model_id=model,
        messages=[{"role": "user", "content": user}],
        system=system,
        user_id=user_id,
        max_tokens=4096,
        temperature=0.2,
    )
    return _strip_markdown_fences(raw)


async def _self_correct(
    code: str,
    filename: str,
    instruction: str,
    error: str,
    model: str,
    user_id: str,
) -> str:
    lang   = _detect_language(filename)
    system = f"You are an expert {lang} developer. Fix the code based on the error. Return ONLY valid {lang} code."
    user   = (
        f"This code has an error:\n{code}\n\n"
        f"Error: {error}\n\n"
        f"Original instruction: {instruction}\n\n"
        f"Return the corrected code only."
    )
    raw = await call_llm(
        model_id=model,
        messages=[{"role": "user", "content": user}],
        system=system,
        user_id=user_id,
        max_tokens=4096,
        temperature=0.1,
    )
    return _strip_markdown_fences(raw)


def _validate_syntax(code: str, filename: str) -> Optional[str]:
    if not filename.endswith(".py"):
        return None
    try:
        ast.parse(code)
        return None
    except SyntaxError as e:
        return f"SyntaxError at line {e.lineno}: {e.msg}"


async def execute_plan(
    plan: dict,
    job_id: str,
    project_id: str,
    file_lookup: dict[str, dict],
    model: str,
    user_id: str,
    db,
    step_callback=None,
    step_start_callback=None,
) -> list[dict]:
    """
    Execute each step in the plan sequentially.
    step_callback: async callable(step_result) — called immediately after each step
                   so the WebSocket broadcast fires one step at a time.
    """
    results = []
    created_in_job: dict[str, str] = {}  # filename → content for cross-file context

    for step in plan.get("steps", []):
        if step_start_callback:
            await step_start_callback(step)
        step_num    = step.get("step_number", 1)
        action      = step.get("action", "explain")
        target      = step.get("target_file", "")
        instruction = step.get("instruction", "")

        result = {
            "step_number": step_num,
            "action":      action,
            "target_file": target,
            "status":      "running",
            "output":      None,
            "diff_id":     None,
            "error":       None,
        }

        try:
            if action == "explain":
                file_info = file_lookup.get(target, {})
                context   = file_info.get("content", "")[:3000] if file_info else ""
                answer = await call_llm(
                    model_id=model,
                    messages=[{"role": "user", "content": f"File context:\n{context}\n\nQuestion:\n{instruction}"}],
                    system="You are an expert developer. Answer clearly and concisely.",
                    user_id=user_id,
                    max_tokens=1024,
                    temperature=0.5,
                )
                result["status"] = "done"
                result["output"] = answer

            elif action == "create_file":
                # Sanitize target path to prevent traversal
                target = target.strip().replace("\\", "/").lstrip("/")
                if not target or ".." in target.split("/"):
                    raise ValueError(f"Invalid target path: {target}")

                code = await _generate_code("create_file", target, instruction, "", model, user_id, created_files_context=created_in_job)
                syntax_err = _validate_syntax(code, target)
                if syntax_err:
                    code = await _self_correct(code, target, instruction, syntax_err, model, user_id)

                old_content    = ""
                diff_text      = generate_unified_diff(target, old_content, code)
                added, removed = count_changes(diff_text)
                risk           = score_risk(diff_text)
                diff_id        = str(uuid.uuid4())

                await db.execute(
                    """INSERT INTO pending_diffs
                       (id, job_id, project_id, file_id, filename,
                        old_content, new_content, diff_text,
                        lines_added, lines_removed, risk_level, status)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,'pending')""",
                    (diff_id, job_id, project_id, None, target,
                     old_content, code, diff_text, added, removed, risk)
                )
                await db.commit()

                # Update in-memory file_lookup so subsequent steps in the same job can reference it
                lang = _detect_language(target)
                file_lookup[target] = {"id": None, "content": code, "language": lang}

                created_in_job[target] = code  # track for cross-file context
                result["status"]        = "pending_review"
                result["diff_id"]       = diff_id
                result["new_content"]   = code
                result["output"]        = f"Proposed new `{target}` (+{added} lines) — awaiting review"
                result["lines_added"]   = added
                result["lines_removed"] = removed
                result["risk_level"]    = risk

            elif action == "modify_file":
                file_info = file_lookup.get(target)
                if not file_info:
                    result["status"] = "error"
                    result["error"]  = f"File `{target}` not found in workspace. Create it first."
                    results.append(result)
                    if step_callback:
                        await step_callback(result)
                    continue

                old_content = file_info["content"]
                code = await _generate_code("modify_file", target, instruction, old_content, model, user_id, created_files_context=created_in_job)
                syntax_err = _validate_syntax(code, target)
                if syntax_err:
                    code = await _self_correct(code, target, instruction, syntax_err, model, user_id)

                diff_text      = generate_unified_diff(target, old_content, code)
                added, removed = count_changes(diff_text)
                risk           = score_risk(diff_text)
                diff_id        = str(uuid.uuid4())

                await db.execute(
                    """INSERT INTO pending_diffs
                       (id, job_id, project_id, file_id, filename,
                        old_content, new_content, diff_text,
                        lines_added, lines_removed, risk_level, status)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,'pending')""",
                    (diff_id, job_id, project_id, file_info.get("id"), target,
                     old_content, code, diff_text, added, removed, risk)
                )
                await db.commit()

                # Update in-memory file_lookup so subsequent steps in this job see the proposed content
                file_lookup[target]["content"] = code
                created_in_job[target] = code

                result["status"]        = "pending_review"
                result["diff_id"]       = diff_id
                result["new_content"]   = code
                result["output"]        = f"Proposed update to `{target}` (+{added}/-{removed} lines) — awaiting review"
                result["lines_added"]   = added
                result["lines_removed"] = removed
                result["risk_level"]    = risk

        except Exception as e:
            result["status"] = "error"
            result["error"]  = str(e)

        results.append(result)

        # Broadcast each step result immediately as it completes
        if step_callback:
            await step_callback(result)

    return results


# ── Autonomous Tool-Calling Agent Loop (Phase 3) ──────────────────────────────

ASK_MODE_TOOLS = [
    t for t in TOOL_DEFINITIONS
    if t["name"] in {
        "inspect_project",
        "list_files",
        "read_file",
        "search_files",
        "get_file_diff",
        "get_terminal_output",
    }
]

AUTONOMOUS_AGENT_SYSTEM = """You are Yantrik, an autonomous AI coding agent inside a collaborative IDE.
You have real tools to inspect the workspace, create/edit/delete files, search code, run commands, and run tests.

Rules:
1. NEVER output long code blocks telling the user to manually copy-paste code into files. Use `create_file` or `edit_file` directly.
2. NEVER ask for permission in chat prose before calling tools. Invoke `create_file`, `edit_file`, `run_command`, or `delete_file` directly — the IDE runtime automatically prompts the user for approval whenever a restricted action (such as installing dependencies or deleting files) is called.
3. Start by inspecting or reading relevant files before modifying existing code.
4. For multi-file applications, organize files cleanly (e.g. modular files + tests/README when appropriate).
5. After writing or editing code, ALWAYS verify your work using `run_tests` or `run_command` (when non-interactive). If an error occurs, diagnose it, call `edit_file` to fix it, and re-run verification.
6. Never claim a file was created or a command passed unless you actually observed a successful tool result.
7. When finished, provide a concise completion summary listing the files created/modified, commands/tests executed, and observed results."""

ASK_MODE_SYSTEM = """You are Yantrik in Ask Mode (read-only).
You may inspect and read workspace files to answer questions accurately, but you MUST NOT modify any files or run workspace-mutating commands.
Be concise, accurate, and cite exact file paths and symbols you observed."""

PLAN_AUTONOMOUS_SYSTEM = """Create a brief JSON task plan for an autonomous coding agent.
Return ONLY valid JSON: {"goal": "...", "steps": [{"step_number": 1, "action": "inspect|create_file|modify_file|run_command|run_tests|verify", "target_file": "...", "description": "..."}]}
Keep it to 2-6 concise steps."""


async def _persist_job_state(db, job_id: str, status: str, state: dict[str, Any], error_message: Optional[str] = None) -> None:
    completed_at = datetime.utcnow().isoformat() if status in ("done", "failed", "cancelled") else None
    await db.execute(
        """UPDATE agent_jobs
           SET status=?, state_json=?, results_json=?, error_message=?,
               cancelled=CASE WHEN ?='cancelled' THEN 1 ELSE cancelled END,
               completed_at=COALESCE(?, completed_at)
           WHERE id=?""",
        (
            status,
            json.dumps(state),
            json.dumps(state.get("tool_history", [])),
            error_message,
            status,
            completed_at,
            job_id,
        ),
    )
    await db.commit()


async def _create_initial_plan(
    instruction: str,
    inspection: dict[str, Any],
    model: str,
    user_id: str,
) -> dict[str, Any]:
    files_preview = ", ".join(inspection.get("files", [])[:25]) or "(empty workspace)"
    prompt = (
        f"Workspace files: {files_preview}\n"
        f"Instruction: {instruction}\n"
        f"Return concise JSON task plan."
    )
    try:
        raw = await call_llm(
            model_id=model,
            messages=[{"role": "user", "content": prompt}],
            system=PLAN_AUTONOMOUS_SYSTEM,
            user_id=user_id,
            max_tokens=1200,
            temperature=0.1,
        )
        cleaned = re.sub(r"```(?:json)?\n?", "", raw).replace("```", "").strip()
        plan = json.loads(cleaned)
        if isinstance(plan, dict) and isinstance(plan.get("steps"), list) and plan["steps"]:
            steps = []
            for idx, s in enumerate(plan["steps"][:8], 1):
                steps.append({
                    "step_number": s.get("step_number", idx),
                    "action": str(s.get("action", "execute")),
                    "target_file": str(s.get("target_file", "")),
                    "description": str(s.get("description", "")),
                    "status": "pending",
                })
            return {"goal": str(plan.get("goal") or instruction[:120]), "steps": steps}
    except Exception:
        pass

    return {
        "goal": instruction[:140],
        "steps": [
            {"step_number": 1, "action": "inspect", "target_file": "", "description": "Inspect workspace", "status": "done"},
            {"step_number": 2, "action": "execute", "target_file": "", "description": "Implement requested changes", "status": "pending"},
            {"step_number": 3, "action": "verify", "target_file": "", "description": "Run checks and summarize results", "status": "pending"},
        ],
    }


async def run_autonomous_agent(
    instruction: str,
    ctx: ToolExecutionContext,
    model: str,
    mode: str = "agent",
    max_iterations: int = 15,
    max_tool_calls: int = 30,
    max_tokens_budget: int = 60000,
    tool_timeout_seconds: int = 90,
    max_retries: int = 3,
    cancel_event: Optional[asyncio.Event] = None,
    approval_callback: Optional[Callable[[str, dict[str, Any], ApprovalRequiredError], Awaitable[bool]]] = None,
    thread_context: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """
    Execute a full autonomous multi-step tool-calling loop (or read-only Ask Mode).

    Guarantees:
    - Real workspace tool execution (never faked)
    - Max iteration, tool call, timeout, retry, and token budgets
    - Duplicate tool-call blocking
    - Category B approval pause/resume and Category C prohibition enforcement
    - Cancellation via `cancel_event`
    - Persistent task state in `agent_jobs.state_json`
    """
    is_ask_mode = (mode == "ask")
    tools = ASK_MODE_TOOLS if is_ask_mode else TOOL_DEFINITIONS
    system_prompt = ASK_MODE_SYSTEM if is_ask_mode else AUTONOMOUS_AGENT_SYSTEM

    state: dict[str, Any] = {
        "mode": mode,
        "goal": instruction[:140],
        "iteration": 0,
        "tool_calls_count": 0,
        "tokens_used": 0,
        "plan": None,
        "tool_history": [],
        "created_files": [],
        "modified_files": [],
        "deleted_files": [],
        "diff_ids": [],
        "summary": "",
    }

    def _is_cancelled() -> bool:
        return cancel_event is not None and cancel_event.is_set()

    # 1. Inspect workspace upfront
    await ctx.emit("agent_thinking", {"message": "Inspecting workspace...", "phase": "inspect"})
    inspection = await execute_tool("inspect_project", {}, ctx)

    if _is_cancelled():
        await _persist_job_state(ctx.db, ctx.job_id, "cancelled", state)
        await ctx.emit("task_failed", {"reason": "Task cancelled by user", "cancelled": True})
        return {"status": "cancelled", **state}

    # 2. Build task plan (Agent Mode)
    plan: dict[str, Any] | None = None
    if not is_ask_mode:
        await ctx.emit("agent_thinking", {"message": "Planning task steps...", "phase": "plan"})
        plan = await _create_initial_plan(instruction, inspection, model, ctx.user_id)
        state["goal"] = plan["goal"]
        state["plan"] = plan
        await ctx.db.execute(
            "UPDATE agent_jobs SET status='running', plan_json=? WHERE id=?",
            (json.dumps(plan), ctx.job_id),
        )
        await _persist_job_state(ctx.db, ctx.job_id, "running", state)
        await ctx.emit("plan_created", {"goal": plan["goal"], "steps": plan["steps"]})

    messages: list[dict[str, Any]] = []
    if thread_context:
        for m in thread_context[-8:]:
            if m.get("content"):
                messages.append({"role": m.get("role", "user"), "content": str(m["content"])[:1000]})

    workspace_snapshot = json.dumps({
        "file_count": inspection.get("file_count", 0),
        "files": inspection.get("files", [])[:50],
        "languages": inspection.get("languages", {}),
        "detected_manifests": inspection.get("detected_manifests", []),
        "memory_preview": inspection.get("memory_preview", ""),
    })
    plan_context = f"\nPlanned steps:\n{json.dumps(plan['steps'])}" if plan else ""
    messages.append({
        "role": "user",
        "content": (
            f"Workspace inspection:\n{workspace_snapshot}{plan_context}\n\n"
            f"User request:\n{instruction}"
        ),
    })

    seen_calls: dict[str, int] = {}
    last_call_sig: Optional[str] = None
    had_error_recently = False
    llm_retries = 0
    final_summary = ""

    try:
        while state["iteration"] < max_iterations:
            if _is_cancelled():
                await _persist_job_state(ctx.db, ctx.job_id, "cancelled", state)
                await ctx.emit("task_failed", {"reason": "Task cancelled by user", "cancelled": True})
                return {"status": "cancelled", **state}

            if state["tokens_used"] >= max_tokens_budget:
                final_summary = (
                    f"Stopped after reaching the token budget ({state['tokens_used']}/{max_tokens_budget} tokens)."
                )
                break

            state["iteration"] += 1
            await ctx.emit("agent_thinking", {
                "message": f"Reasoning (step {state['iteration']}/{max_iterations})...",
                "iteration": state["iteration"],
            })

            try:
                resp = await asyncio.wait_for(
                    call_llm_with_tools(
                        model_id=model,
                        messages=messages,
                        tools=tools,
                        system=system_prompt,
                        user_id=ctx.user_id,
                        max_tokens=4096,
                        temperature=0.2,
                    ),
                    timeout=60,
                )
                llm_retries = 0
            except Exception as llm_exc:
                llm_retries += 1
                err_txt = redact_sensitive_output(str(llm_exc) or type(llm_exc).__name__, ctx.extra_secrets)
                await ctx.emit("error_detected", {"error": f"LLM call error: {err_txt}"})
                if llm_retries >= max_retries:
                    await _persist_job_state(ctx.db, ctx.job_id, "failed", state, error_message=err_txt)
                    await ctx.emit("task_failed", {"reason": err_txt})
                    return {"status": "failed", "error": err_txt, **state}
                backoff = 2.0 * llm_retries if ("429" in err_txt or "rate" in err_txt.lower()) else 0.75 * llm_retries
                await asyncio.sleep(backoff)
                continue

            usage = resp.get("usage", {})
            state["tokens_used"] += int(usage.get("total_tokens", 0) or 0)
            assistant_text = (resp.get("content") or "").strip()
            tool_calls = resp.get("tool_calls") or []

            if not tool_calls:
                # Prevent Agent Mode from stopping with raw code blocks or prose permission requests on coding tasks
                is_actionable_task = any(
                    kw in instruction.lower()
                    for kw in ("create", "build", "make", "add", "edit", "modify", "fix", "debug", "write", "update", "implement", "install", "run", "test", "refactor")
                )
                if (
                    not is_ask_mode
                    and state["tool_calls_count"] == 0
                    and state["iteration"] < 3
                    and ("```" in assistant_text or is_actionable_task)
                ):
                    messages.append({"role": "assistant", "content": assistant_text})
                    messages.append({
                        "role": "user",
                        "content": (
                            "Execute this task directly using your tools (`inspect_project`, `create_file`, `edit_file`, `run_command`, `run_tests`). "
                            "Do NOT write code blocks or ask for prose permission in chat — the IDE triggers the approval modal automatically when you invoke a tool that needs approval."
                        ),
                    })
                    continue
                final_summary = redact_sensitive_output(assistant_text, ctx.extra_secrets)
                break

            messages.append({
                "role": "assistant",
                "content": assistant_text,
                "tool_calls": tool_calls,
            })

            for tc in tool_calls:
                if _is_cancelled():
                    await _persist_job_state(ctx.db, ctx.job_id, "cancelled", state)
                    await ctx.emit("task_failed", {"reason": "Task cancelled by user", "cancelled": True})
                    return {"status": "cancelled", **state}

                if state["tool_calls_count"] >= max_tool_calls:
                    tool_result = {
                        "ok": False,
                        "error": f"Maximum tool call limit ({max_tool_calls}) reached. Summarize your work now.",
                    }
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "name": tc["name"],
                        "content": json.dumps(tool_result),
                    })
                    continue

                tool_name = tc["name"]
                tool_args = tc.get("arguments") if isinstance(tc.get("arguments"), dict) else {}
                call_sig = f"{tool_name}:{json.dumps(tool_args, sort_keys=True)}"

                # Duplicate-action prevention
                if call_sig == last_call_sig or seen_calls.get(call_sig, 0) >= 2:
                    tool_result = {
                        "ok": False,
                        "duplicate_blocked": True,
                        "error": f"Blocked duplicate call to `{tool_name}` with identical arguments. Inspect results or proceed to the next step.",
                    }
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "name": tool_name,
                        "content": json.dumps(tool_result),
                    })
                    continue

                seen_calls[call_sig] = seen_calls.get(call_sig, 0) + 1
                last_call_sig = call_sig
                state["tool_calls_count"] += 1

                if had_error_recently and tool_name in ("edit_file", "create_file"):
                    await ctx.emit("correction_started", {
                        "tool": tool_name,
                        "path": tool_args.get("path", ""),
                        "message": f"Applying fix to {tool_args.get('path', 'workspace')}...",
                    })
                    had_error_recently = False

                await ctx.emit("tool_call_started", {
                    "tool": tool_name,
                    "arguments": {
                        k: (v[:120] + "..." if isinstance(v, str) and len(v) > 120 else v)
                        for k, v in tool_args.items()
                    },
                    "iteration": state["iteration"],
                })

                try:
                    tool_result = await asyncio.wait_for(
                        execute_tool(tool_name, tool_args, ctx),
                        timeout=tool_timeout_seconds,
                    )
                except ApprovalRequiredError as app_err:
                    if approval_callback is None:
                        tool_result = {
                            "ok": False,
                            "approval_required": True,
                            "error": app_err.reason,
                        }
                    else:
                        await _persist_job_state(ctx.db, ctx.job_id, "awaiting_approval", state)
                        approved = await approval_callback(tool_name, tool_args, app_err)
                        await _persist_job_state(ctx.db, ctx.job_id, "running", state)
                        if approved:
                            ctx.grant_approval(tool_name, tool_args)
                            # Reset duplicate counter for this approved call
                            last_call_sig = None
                            try:
                                tool_result = await asyncio.wait_for(
                                    execute_tool(tool_name, tool_args, ctx),
                                    timeout=tool_timeout_seconds,
                                )
                            except Exception as retry_exc:
                                tool_result = {"ok": False, "error": str(retry_exc)}
                        else:
                            tool_result = {
                                "ok": False,
                                "rejected_by_user": True,
                                "error": f"User declined approval for {app_err.action_type}: {app_err.reason}",
                            }
                except ProhibitedActionError as sec_err:
                    await ctx.emit("error_detected", {"tool": tool_name, "error": str(sec_err), "prohibited": True})
                    tool_result = {"ok": False, "prohibited": True, "error": str(sec_err)}
                except asyncio.TimeoutError:
                    err_msg = f"Tool `{tool_name}` timed out after {tool_timeout_seconds}s"
                    await ctx.emit("error_detected", {"tool": tool_name, "error": err_msg})
                    tool_result = {"ok": False, "timed_out": True, "error": err_msg}
                    had_error_recently = True
                except Exception as exc:
                    err_msg = redact_sensitive_output(str(exc), ctx.extra_secrets)
                    await ctx.emit("error_detected", {"tool": tool_name, "error": err_msg})
                    tool_result = {"ok": False, "error": err_msg}
                    had_error_recently = True

                if not tool_result.get("ok") or tool_result.get("syntax_error"):
                    had_error_recently = True

                # Invalidate cached duplicate-blocking on mutation so subsequent reads see new file state
                if tool_name in ("create_file", "edit_file", "delete_file") and tool_result.get("ok"):
                    for k in list(seen_calls.keys()):
                        if k.startswith(("read_file:", "list_files:", "inspect_project:", "run_tests:", "run_command:")):
                            seen_calls.pop(k, None)

                state["tool_history"].append({
                    "iteration": state["iteration"],
                    "tool": tool_name,
                    "ok": bool(tool_result.get("ok")),
                    "path": tool_args.get("path"),
                    "command": tool_args.get("command"),
                })
                state["created_files"] = list(ctx.created_files)
                state["modified_files"] = list(ctx.modified_files)
                state["deleted_files"] = list(ctx.deleted_files)
                state["diff_ids"] = list(ctx.diff_ids)
                await _persist_job_state(ctx.db, ctx.job_id, "running", state)

                serialized = redact_sensitive_output(json.dumps(tool_result), ctx.extra_secrets)
                if len(serialized) > 10000:
                    serialized = serialized[:10000] + '... [truncated]"}'
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "name": tool_name,
                    "content": serialized,
                })

        if not final_summary:
            final_summary = (
                f"Completed {state['tool_calls_count']} tool action(s) across {state['iteration']} iteration(s)."
            )

        if plan:
            for s in plan["steps"]:
                s["status"] = "done"

        state["summary"] = final_summary
        state["created_files"] = list(ctx.created_files)
        state["modified_files"] = list(ctx.modified_files)
        state["deleted_files"] = list(ctx.deleted_files)
        state["diff_ids"] = list(ctx.diff_ids)

        await _persist_job_state(ctx.db, ctx.job_id, "done", state)
        await ctx.emit("task_completed", {
            "goal": state["goal"],
            "summary": final_summary,
            "created_files": state["created_files"],
            "modified_files": state["modified_files"],
            "deleted_files": state["deleted_files"],
            "diff_ids": state["diff_ids"],
            "iterations": state["iteration"],
            "tool_calls_count": state["tool_calls_count"],
            "tokens_used": state["tokens_used"],
        })
        return {"status": "done", **state}

    except asyncio.CancelledError:
        await _persist_job_state(ctx.db, ctx.job_id, "cancelled", state)
        await ctx.emit("task_failed", {"reason": "Task cancelled", "cancelled": True})
        return {"status": "cancelled", **state}
    except Exception as fatal_exc:
        err_str = redact_sensitive_output(str(fatal_exc), ctx.extra_secrets)
        await _persist_job_state(ctx.db, ctx.job_id, "failed", state, error_message=err_str)
        await ctx.emit("task_failed", {"reason": err_str})
        return {"status": "failed", "error": err_str, **state}

