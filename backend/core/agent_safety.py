"""
agent_safety.py — Safety classification, workspace boundary enforcement,
secret redaction, and controlled command execution for the autonomous agent.

Execution Categories:
  A (Safe):       read/search/list/inspect, create new files, minor edits, ordinary tests
  B (Approval):   delete_file, substantial overwrites, dependency installs,
                  elevated commands, external service access
  C (Prohibited): path traversal, reading/exposing secrets/env, accessing other
                  workspaces, untrusted arbitrary host shell without isolation
"""
import asyncio
import os
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional


class ProhibitedActionError(PermissionError):
    """Raised immediately when an action violates Category C safety boundaries."""


class ApprovalRequiredError(Exception):
    """Raised when an action falls into Category B and requires user approval."""

    def __init__(self, action_type: str, reason: str, risk_level: str = "high"):
        super().__init__(reason)
        self.action_type = action_type
        self.reason = reason
        self.risk_level = risk_level


@dataclass
class SafetyDecision:
    category: str  # "A" | "B" | "C"
    action_type: str
    reason: str
    risk_level: str = "low"


_SECRET_PATTERNS = [
    re.compile(r"gsk_[A-Za-z0-9]{10,}"),
    re.compile(r"sk-(?:proj-|ant-)?[A-Za-z0-9_-]{12,}"),
    re.compile(r"AIza[0-9A-Za-z_-]{16,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
]

_SENSITIVE_PATH_PARTS = {
    ".env",
    ".git",
    "firebase-credentials.json",
    "id_rsa",
    "id_ed25519",
}

_PROHIBITED_CMD_PATTERNS = [
    re.compile(r"(?:^|[;&|\s])(?:printenv|env|set)\s*(?:$|[|;>&])", re.I),
    re.compile(r"\bos\.environ\b|\bprocess\.env\b", re.I),
    re.compile(r"(?:/etc/(?:passwd|shadow)|c:\\\\windows\\\\system32|\.ssh[/\\]|aws[/\\]credentials)", re.I),
    re.compile(r"\brm\s+-rf\s+/(?:\s|$)", re.I),
    re.compile(r"\b(?:mkfs|dd\s+if=|format\s+[a-z]:)\b", re.I),
    re.compile(r"(?:curl|wget)[^|;\n]*\|\s*(?:sh|bash|powershell|pwsh)", re.I),
    re.compile(r"\b(?:JWT_SECRET|ENCRYPTION_SECRET|SUPABASE_SERVICE_KEY|GROQ_API_KEY)\b"),
]

_INSTALL_PATTERNS = [
    re.compile(r"\b(?:pip3?|uv\s+pip)\s+install\b", re.I),
    re.compile(r"\bpython(?:\.exe)?\s+-m\s+pip\s+install\b", re.I),
    re.compile(r"\b(?:npm|pnpm|yarn|bun)\s+(?:install|i|add)\b", re.I),
    re.compile(r"\b(?:apt-get|apt|brew|choco|winget)\s+install\b", re.I),
]

_ELEVATED_PATTERNS = [
    re.compile(r"\b(?:sudo|doas|su|runas)\b", re.I),
    re.compile(r"\b(?:chmod|chown|icacls|takeown)\b", re.I),
]

_EXTERNAL_PATTERNS = [
    re.compile(r"\b(?:curl|wget|Invoke-WebRequest|iwr|ssh|scp|sftp|nc|ncat|telnet)\b", re.I),
    re.compile(r"\bgit\s+(?:clone|fetch|pull|push|remote)\b", re.I),
]

_SAFE_TEST_PREFIXES = (
    "pytest",
    "python -m pytest",
    "python -m unittest",
    "python3 -m pytest",
    "python3 -m unittest",
    "npm test",
    "npm run test",
    "npx vitest",
    "node --test",
    "vitest",
)


def sanitize_workspace_path(raw_path: str, allow_empty: bool = False) -> str:
    """
    Validate and normalize a relative path within a project workspace.
    Rejects traversal, absolute paths, drive letters, null bytes, and secret dotfiles.
    """
    if raw_path is None:
        raw_path = ""
    if "\x00" in raw_path:
        raise ProhibitedActionError("Null byte in path is prohibited")
    cleaned = raw_path.strip().replace("\\", "/")
    if not cleaned:
        if allow_empty:
            return ""
        raise ProhibitedActionError("File path cannot be empty")
    if cleaned.startswith("/") or (len(cleaned) >= 2 and cleaned[1] == ":"):
        raise ProhibitedActionError(f"Absolute paths outside workspace are prohibited: {raw_path}")
    norm = posixpath.normpath(cleaned).lstrip("/")
    if norm == "." and allow_empty:
        return ""
    parts = norm.split("/")
    if not norm or norm == "." or any(p in ("", ".", "..") for p in parts) or len(norm) > 300:
        raise ProhibitedActionError(f"Path traversal or invalid workspace path prohibited: {raw_path}")

    lower_parts = [p.lower() for p in parts]
    leaf = lower_parts[-1]
    if (
        any(p in _SENSITIVE_PATH_PARTS for p in lower_parts)
        or (leaf.startswith(".env") and leaf != ".env.example")
        or leaf.endswith((".pem", ".key", ".p12", ".pfx", ".db", ".sqlite", ".sqlite3"))
    ):
        raise ProhibitedActionError(f"Access to sensitive/secret file '{norm}' is prohibited")
    return norm


_ANSI_RE = re.compile(r"\x1B\[[0-9;]*[A-Za-z]")


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text or "")


def redact_sensitive_output(text: str, extra_secrets: Optional[list[str]] = None) -> str:
    """Strip known secret tokens and configured backend secrets from output."""
    if not text:
        return ""
    out = text
    for env_key in ("JWT_SECRET", "ENCRYPTION_SECRET", "SUPABASE_SERVICE_KEY", "GROQ_API_KEY"):
        val = os.getenv(env_key, "").strip()
        if len(val) >= 8 and val in out:
            out = out.replace(val, "[REDACTED]")
    if extra_secrets:
        for secret in extra_secrets:
            if secret and len(secret) >= 8 and secret in out:
                out = out.replace(secret, "[REDACTED]")
    for rx in _SECRET_PATTERNS:
        out = rx.sub("[REDACTED_SECRET]", out)
    return strip_ansi(out)


def build_sandboxed_env() -> dict[str, str]:
    """Return a minimal subprocess environment stripped of backend secrets."""
    safe_keys = (
        "PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT",
        "TEMP", "TMP", "HOME", "USERPROFILE", "LANG", "LC_ALL",
    )
    env = {k: os.environ[k] for k in safe_keys if k in os.environ}
    py_bin_dir = os.path.dirname(sys.executable)
    if py_bin_dir:
        existing_path = env.get("PATH", "")
        env["PATH"] = f"{py_bin_dir}{os.pathsep}{existing_path}" if existing_path else py_bin_dir
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def classify_file_write(
    path: str,
    existing_content: Optional[str],
    new_content: str,
    lines_changed: int = 0,
) -> SafetyDecision:
    """Classify create_file / edit_file into Category A (safe) or B (approval required)."""
    sanitize_workspace_path(path)
    if existing_content is None:
        return SafetyDecision("A", "create_file", "Create new workspace file", "low")

    old_lines = existing_content.splitlines()
    if len(old_lines) > 40 and (
        new_content.strip() == ""
        or lines_changed > max(100, int(len(old_lines) * 0.6))
    ):
        return SafetyDecision(
            "B",
            "overwrite_substantial",
            f"Substantial modification to `{path}` ({lines_changed} lines changed across {len(old_lines)} existing lines)",
            "high",
        )
    return SafetyDecision("A", "edit_file", "Edit workspace file", "low")


def classify_command(command: str, is_test_tool: bool = False) -> SafetyDecision:
    """Classify a shell/test command into Category A, B, or C."""
    cmd = (command or "").strip()
    if not cmd:
        raise ProhibitedActionError("Empty command is prohibited")
    if "\x00" in cmd:
        raise ProhibitedActionError("Invalid command containing null byte")

    for rx in _PROHIBITED_CMD_PATTERNS:
        if rx.search(cmd):
            raise ProhibitedActionError(
                "Command attempts to access environment secrets or prohibited host paths"
            )

    if ".." in cmd.replace("\\", "/").split("/"):
        raise ProhibitedActionError("Parent directory traversal ('..') in command is prohibited")

    for rx in _ELEVATED_PATTERNS:
        if rx.search(cmd):
            return SafetyDecision(
                "B",
                "elevated_command",
                f"Command requests elevated or permission-changing operation: `{cmd}`",
                "high",
            )

    for rx in _INSTALL_PATTERNS:
        if rx.search(cmd):
            return SafetyDecision(
                "B",
                "install_dependency",
                f"Command installs packages/dependencies: `{cmd}`",
                "medium",
            )

    for rx in _EXTERNAL_PATTERNS:
        if rx.search(cmd):
            return SafetyDecision(
                "B",
                "external_service",
                f"Command accesses external network/remote services: `{cmd}`",
                "high",
            )

    if is_test_tool:
        low = cmd.lower()
        if any(low.startswith(prefix) for prefix in _SAFE_TEST_PREFIXES):
            return SafetyDecision("A", "run_tests", "Execute workspace test suite", "low")

    return SafetyDecision("A", "run_command", "Execute workspace command", "low")


def _get_sandbox_workspace_dir(project_id: str) -> str:
    """Return a persistent per-project temp workspace dir so approved installs (node_modules, etc.) persist across commands."""
    base = os.path.join(tempfile.gettempdir(), "yantrik_workspaces")
    safe_pid = re.sub(r"[^a-zA-Z0-9_-]", "_", project_id or "default")
    proj_dir = os.path.join(base, safe_pid)
    os.makedirs(proj_dir, exist_ok=True)
    return proj_dir


def _materialize_files(root_dir: str, file_lookup: dict[str, dict]) -> None:
    """Safely write workspace files into an isolated execution root directory without wiping node_modules."""
    abs_root = os.path.abspath(root_dir)
    expected_rel = set()
    for rel_path, info in file_lookup.items():
        try:
            clean = sanitize_workspace_path(rel_path)
        except ProhibitedActionError:
            continue
        expected_rel.add(clean)
        target = os.path.abspath(os.path.join(abs_root, clean))
        if not target.startswith(abs_root + os.sep):
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        new_text = info.get("content") or ""
        try:
            if os.path.exists(target):
                with open(target, "r", encoding="utf-8", errors="ignore") as existing_fh:
                    if existing_fh.read() == new_text:
                        continue
        except Exception:
            pass
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(new_text)

    # Remove files deleted from DB workspace (never touch node_modules/venv/caches)
    preserve_dirs = {"node_modules", "__pycache__", ".pytest_cache", ".venv", "venv", ".git", "dist", "build"}
    for cur_root, dirs, files in os.walk(abs_root):
        dirs[:] = [d for d in dirs if d not in preserve_dirs]
        for fname in files:
            abs_p = os.path.join(cur_root, fname)
            rel_p = os.path.relpath(abs_p, abs_root).replace("\\", "/")
            if rel_p not in expected_rel:
                try:
                    os.unlink(abs_p)
                except Exception:
                    pass


def _collect_workspace_changes(root_dir: str, before_lookup: dict[str, dict]) -> dict[str, str]:
    """Read modified/created text files produced inside an isolated execution directory."""
    updated: dict[str, str] = {}
    abs_root = os.path.abspath(root_dir)
    for cur_root, dirs, files in os.walk(abs_root):
        dirs[:] = [d for d in dirs if d not in {"__pycache__", ".pytest_cache", "node_modules", ".git", "venv", ".venv", "dist", "build"}]
        for fname in files:
            if fname in {"package-lock.json", "yarn.lock", "pnpm-lock.yaml"}:
                continue
            abs_p = os.path.join(cur_root, fname)
            rel_p = os.path.relpath(abs_p, abs_root).replace("\\", "/")
            try:
                sanitize_workspace_path(rel_p)
            except ProhibitedActionError:
                continue
            if os.path.getsize(abs_p) > 256 * 1024:
                continue
            try:
                with open(abs_p, "r", encoding="utf-8") as fh:
                    content = fh.read()
            except Exception:
                continue
            old = before_lookup.get(rel_p, {}).get("content")
            if old != content:
                updated[rel_p] = content
    return updated


async def execute_controlled_command(
    command: str,
    file_lookup: dict[str, dict],
    working_directory: str = "",
    timeout_seconds: int = 45,
    desktop_exec_callback: Optional[Callable[[str, str, int], Awaitable[dict]]] = None,
    extra_secrets: Optional[list[str]] = None,
    project_id: str = "default",
) -> dict:
    """
    Execute a command either via the user's Electron Desktop PTY session
    (when connected in desktop mode) or in a controlled backend sandbox.

    Hosted multi-tenant deployments should set SANDBOX_RUNNER=docker so arbitrary
    commands run inside an ephemeral container (`--network=none`).
    """
    clean_subdir = sanitize_workspace_path(working_directory, allow_empty=True)

    # Desktop PTY path (executes in local project folder via Electron node-pty)
    if desktop_exec_callback is not None:
        res = await desktop_exec_callback(command, clean_subdir, timeout_seconds)
        return {
            "ok": res.get("exit_code", 1) == 0,
            "exit_code": res.get("exit_code", 1),
            "stdout": redact_sensitive_output(res.get("stdout", ""), extra_secrets)[:8000],
            "stderr": redact_sensitive_output(res.get("stderr", ""), extra_secrets)[:4000],
            "executor": "desktop_pty",
            "timed_out": bool(res.get("timed_out", False)),
            "updated_files": {},
        }

    # Hosted container enforcement check
    from core.config import is_production
    sandbox_mode = os.getenv("SANDBOX_RUNNER", "tempdir").strip().lower()
    is_prod = is_production()
    if is_prod and sandbox_mode != "docker" and os.getenv("ALLOW_WEB_TERMINAL", "false").lower() != "true":
        # Allow safe Python/Node single-command runners only if explicitly permitted,
        # otherwise require SANDBOX_RUNNER=docker on multi-tenant hosted servers.
        raise ProhibitedActionError(
            "Hosted production command execution requires SANDBOX_RUNNER=docker "
            "or Yantrik Desktop PTY. Arbitrary host shell execution is disabled."
        )

    tmp_dir = _get_sandbox_workspace_dir(project_id)
    _materialize_files(tmp_dir, file_lookup)
    cwd = os.path.join(tmp_dir, clean_subdir) if clean_subdir else tmp_dir
    os.makedirs(cwd, exist_ok=True)

    loop = asyncio.get_running_loop()

    def _run_subproc() -> tuple[int, str, str, bool]:
        if sandbox_mode == "docker" and shutil.which("docker"):
            docker_cmd = [
                "docker", "run", "--rm",
                "--network=none",
                "--memory=256m",
                "--cpus=0.5",
                "--pids-limit=64",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "-v", f"{os.path.abspath(tmp_dir)}:/workspace",
                "-w", f"/workspace/{clean_subdir}" if clean_subdir else "/workspace",
                os.getenv("SANDBOX_DOCKER_IMAGE", "python:3.12-slim"),
                "sh", "-c", command,
            ]
            try:
                p = subprocess.run(
                    docker_cmd,
                    capture_output=True,
                    text=True,
                    timeout=timeout_seconds,
                )
                return p.returncode, p.stdout, p.stderr, False
            except subprocess.TimeoutExpired:
                return 124, "", f"Command timed out after {timeout_seconds}s", True

        use_shell = sys.platform == "win32"
        run_args = command if use_shell else shlex.split(command)
        if not use_shell and run_args and run_args[0] == "python":
            run_args[0] = sys.executable
        elif use_shell and command.startswith("python "):
            run_args = f'"{sys.executable}" {command[7:]}'
        try:
            p = subprocess.run(
                run_args,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                cwd=cwd,
                env=build_sandboxed_env(),
                shell=use_shell,
            )
            return p.returncode, p.stdout, p.stderr, False
        except subprocess.TimeoutExpired:
            return 124, "", f"Command timed out after {timeout_seconds}s", True
        except FileNotFoundError as fnf:
            return 127, "", f"Runtime not found: {fnf}", False

    exit_code, stdout, stderr, timed_out = await loop.run_in_executor(None, _run_subproc)
    updated_files = _collect_workspace_changes(tmp_dir, file_lookup)

    return {
        "ok": exit_code == 0 and not timed_out,
        "exit_code": exit_code,
        "stdout": redact_sensitive_output(stdout, extra_secrets)[:8000],
        "stderr": redact_sensitive_output(stderr, extra_secrets)[:4000],
        "executor": "docker_sandbox" if sandbox_mode == "docker" else "isolated_tempdir",
        "timed_out": timed_out,
        "updated_files": updated_files,
    }
