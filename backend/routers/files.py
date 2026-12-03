"""
routers/files.py — Workspace file management + diff Accept/Reject + version history

File limits per tier:
  Free  : 10 files, 50KB  per file
  BYOK  : 50 files, 200KB per file
  Ollama: 100 files, 500KB per file
"""
import uuid, io, zipfile
from datetime import datetime
from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from core.database import get_db, DB_PATH
from core.auth import get_current_user
import aiosqlite

router = APIRouter()

# ── Tier limits ───────────────────────────────────────────────────────────────

TIER_LIMITS = {
    "free":   {"max_files": 10,  "max_bytes": 50  * 1024},        # 50KB
    "byok":   {"max_files": 50,  "max_bytes": 200 * 1024},        # 200KB
    "ollama": {"max_files": 100, "max_bytes": 500 * 1024},        # 500KB
}

async def _get_user_tier(user_id: str, db) -> str:
    return "ollama"  # Testing phase — all users get max limits
    # Original code commented out below:
    # async with db.execute(
    #     "SELECT byok_enabled, ollama_enabled FROM users WHERE id=?", (user_id,)
    # ) as cur:
    #     row = await cur.fetchone()
    # if not row:
    #     return "free"
    # if row["ollama_enabled"]:
    #     return "ollama"
    # if row["byok_enabled"]:
    #     return "byok"
    # return "free"

async def _check_file_limits(project_id: str, user_id: str, content: str, db):
    """Raises HTTPException if user is over their tier's file or size limit."""
    tier   = await _get_user_tier(user_id, db)
    limits = TIER_LIMITS[tier]

    # Check file count
    async with db.execute(
        "SELECT COUNT(*) as c FROM workspace_files WHERE project_id=?", (project_id,)
    ) as cur:
        row = await cur.fetchone()
    file_count = row["c"] if row else 0

    if file_count >= limits["max_files"]:
        raise HTTPException(
            status_code=400,
            detail=f"File limit reached ({limits['max_files']} files on {tier} plan)."
        )

    # Check file size
    size_bytes = len(content.encode("utf-8"))
    if size_bytes > limits["max_bytes"]:
        raise HTTPException(
            status_code=400,
            detail=f"File too large ({size_bytes // 1024}KB). Limit is {limits['max_bytes'] // 1024}KB on {tier} plan."
        )

async def _check_size_only(user_id: str, content: str, db):
    """For updates — only check size, not count."""
    tier   = await _get_user_tier(user_id, db)
    limits = TIER_LIMITS[tier]
    size_bytes = len(content.encode("utf-8"))
    if size_bytes > limits["max_bytes"]:
        raise HTTPException(
            status_code=400,
            detail=f"File too large ({size_bytes // 1024}KB). Limit is {limits['max_bytes'] // 1024}KB on {tier} plan."
        )

# ── Schemas ───────────────────────────────────────────────────────────────────

class CreateFileRequest(BaseModel):
    filename: str
    content:  str = ""
    language: str = ""

class UpdateFileRequest(BaseModel):
    content: str
    message: str = "Manual save"

# ── Helpers ───────────────────────────────────────────────────────────────────

def _sanitize_rel_path(raw: str) -> str:
    """Normalize and validate a relative workspace path, rejecting traversal or absolute paths."""
    import posixpath
    if not raw or "\x00" in raw:
        raise HTTPException(status_code=400, detail="Invalid filename")
    normalized = raw.strip().replace("\\", "/")
    if normalized.startswith("/") or (len(normalized) >= 2 and normalized[1] == ":"):
        raise HTTPException(status_code=400, detail="Absolute paths are not allowed")
    clean = posixpath.normpath(normalized).lstrip("/")
    parts = clean.split("/")
    if not clean or clean == "." or any(p in ("", ".", "..") for p in parts) or len(clean) > 300:
        raise HTTPException(status_code=400, detail="Invalid path or path traversal rejected")
    return clean


def _build_sandboxed_env() -> dict[str, str]:
    """Return a minimal subprocess environment stripped of backend secrets."""
    safe_keys = ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "HOME", "USERPROFILE", "LANG", "LC_ALL")
    env = {k: _os.environ[k] for k in safe_keys if k in _os.environ}
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _detect_language(filename: str) -> str:
    ext_map = {
        ".py": "python", ".ts": "typescript", ".tsx": "typescript",
        ".js": "javascript", ".jsx": "javascript", ".html": "html",
        ".css": "css", ".json": "json", ".md": "markdown",
        ".sh": "bash", ".yaml": "yaml", ".yml": "yaml",
        ".sql": "sql", ".rs": "rust", ".go": "go", ".cpp": "cpp",
        ".c": "c", ".java": "java", ".rb": "ruby", ".php": "php",
    }
    for ext, lang in ext_map.items():
        if filename.endswith(ext):
            return lang
    return "plaintext"

async def _assert_member(project_id: str, user_id: str, db):
    async with db.execute(
        "SELECT 1 FROM project_members WHERE project_id=? AND user_id=?",
        (project_id, user_id)
    ) as cur:
        if not await cur.fetchone():
            raise HTTPException(status_code=403, detail="Not a member of this project")

async def _save_version(file_id: str, project_id: str, content: str, saved_by: str, message: str, db):
    vid = str(uuid.uuid4())
    await db.execute(
        "INSERT INTO file_versions (id, file_id, project_id, content, saved_by, message) VALUES (?,?,?,?,?,?)",
        (vid, file_id, project_id, content, saved_by, message)
    )


# ── Model endpoints (registered first to avoid /{project_id} shadowing) ──────

@router.get("/models")
async def get_models(current=Depends(get_current_user), db=Depends(get_db)):
    from core.models import ALL_MODELS
    from core.launch import is_free_window
    if is_free_window():
        return [{**m, "available": True} for m in ALL_MODELS]
    async with db.execute(
        "SELECT byok_enabled, ollama_enabled FROM users WHERE id=?", (current["sub"],)
    ) as cur:
        row = await cur.fetchone()
    byok   = bool(row["byok_enabled"])   if row else False
    ollama = bool(row["ollama_enabled"]) if row else False
    result = []
    for m in ALL_MODELS:
        available = (
            m["tier"] == "free" or
            (m["tier"] == "byok"   and byok) or
            (m["tier"] == "ollama" and ollama)
        )
        result.append({**m, "available": available})
    return result

@router.get("/models/live")
async def get_live_models(current=Depends(get_current_user), db=Depends(get_db)):
    """
    Returns only models the user can actually USE right now —
    by querying each provider API they have keys for.
    Falls back to static list if fetch fails.
    """
    import os
    import httpx
    from core.models import MODEL_DISPLAY, is_groq_chat_model, groq_model_sort_key
    from core.encryption import decrypt

    user_id = current["sub"]
    available_models = []

    # Fetch all API keys for this user (encrypted)
    async with db.execute(
        "SELECT provider, key_value FROM user_api_keys WHERE user_id=?",
        (user_id,)
    ) as cur:
        key_rows = await cur.fetchall()

    # Decrypt keys
    keys = {}
    for row in key_rows:
        try:
            keys[row["provider"]] = decrypt(row["key_value"])
        except Exception:
            keys[row["provider"]] = row["key_value"]

    # ── Groq ─────────────────────────────────────────────────────
    groq_key = keys.get("groq") or os.environ.get("GROQ_API_KEY", "")
    if groq_key:
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                r = await client.get(
                    "https://api.groq.com/openai/v1/models",
                    headers={"Authorization": f"Bearer {groq_key}"}
                )
                if r.status_code == 200:
                    chat_ids = sorted(
                        (m["id"] for m in r.json().get("data", []) if is_groq_chat_model(m["id"])),
                        key=groq_model_sort_key,
                    )
                    for mid in chat_ids:
                        info = MODEL_DISPLAY.get(mid)
                        available_models.append({
                            "id": mid,
                            "name": info["name"] if info else mid,
                            "provider": "groq", "available": True,
                            "source": "live"
                        })
        except Exception:
            for mid, info in MODEL_DISPLAY.items():
                if info["provider"] == "groq":
                    available_models.append({
                        "id": mid, "name": info["name"],
                        "provider": "groq", "available": bool(groq_key),
                        "source": "static"
                    })

    # ── OpenAI ───────────────────────────────────────────────────
    openai_key = keys.get("openai", "")
    if openai_key:
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                r = await client.get(
                    "https://api.openai.com/v1/models",
                    headers={"Authorization": f"Bearer {openai_key}"}
                )
                if r.status_code == 200:
                    known_openai = {k for k, v in MODEL_DISPLAY.items() if v["provider"] == "openai"}
                    live_ids = {m["id"] for m in r.json().get("data", [])}
                    for mid in known_openai:
                        available_models.append({
                            "id": mid,
                            "name": MODEL_DISPLAY[mid]["name"],
                            "provider": "openai",
                            "available": mid in live_ids,
                            "source": "live"
                        })
        except Exception:
            for mid, info in MODEL_DISPLAY.items():
                if info["provider"] == "openai":
                    available_models.append({
                        "id": mid, "name": info["name"],
                        "provider": "openai", "available": True,
                        "source": "static"
                    })

    # ── Anthropic ────────────────────────────────────────────────
    if keys.get("anthropic"):
        for mid, info in MODEL_DISPLAY.items():
            if info["provider"] == "anthropic":
                available_models.append({
                    "id": mid, "name": info["name"],
                    "provider": "anthropic", "available": True,
                    "source": "static"
                })

    # ── Google ───────────────────────────────────────────────────
    if keys.get("google"):
        for mid, info in MODEL_DISPLAY.items():
            if info["provider"] == "google":
                available_models.append({
                    "id": mid, "name": info["name"],
                    "provider": "google", "available": True,
                    "source": "static"
                })

    # ── Ollama ───────────────────────────────────────────────────
    ollama_url = keys.get("ollama_url", "http://localhost:11434")
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            r = await client.get(f"{ollama_url}/api/tags")
            if r.status_code == 200:
                for m in r.json().get("models", []):
                    tag = m["name"]
                    available_models.append({
                        "id": f"ollama/{tag}",
                        "name": f"Ollama: {tag}",
                        "provider": "ollama",
                        "available": True,
                        "source": "live"
                    })
    except Exception:
        pass

    # Fallback if nothing available
    if not available_models:
        for mid, info in MODEL_DISPLAY.items():
            if info["provider"] == "groq":
                available_models.append({
                    "id": mid, "name": info["name"],
                    "provider": "groq", "available": False,
                    "source": "static"
                })

    return available_models


# ── Folder creation (virtual — via .gitkeep placeholder) ──────────────────────

class CreateFolderBody(BaseModel):
    folder_path: str  # e.g. "backend" or "frontend/src"

@router.post("/{project_id}/folders")
async def create_folder(project_id: str, body: CreateFolderBody,
                        current=Depends(get_current_user), db=Depends(get_db)):
    """
    Folders are virtual in Yantrik — they exist as long as files inside them exist.
    Creating a folder inserts a .gitkeep placeholder file so the folder appears
    immediately in the tree even before files are added to it.
    """
    import posixpath
    await _assert_member(project_id, current["sub"], db)
    folder = _sanitize_rel_path(body.folder_path.strip().rstrip("/\\"))
    placeholder = posixpath.join(folder, ".gitkeep")
    file_id = str(uuid.uuid4())
    async with db.execute(
        "SELECT id FROM workspace_files WHERE project_id=? AND filename=?",
        (project_id, placeholder)
    ) as cur:
        exists = await cur.fetchone()
    if not exists:
        await db.execute(
            "INSERT INTO workspace_files (id, project_id, filename, content, language, created_by) VALUES (?,?,?,?,?,?)",
            (file_id, project_id, placeholder, "", "plaintext", current["sub"])
        )
        await db.commit()
    return {"ok": True, "folder": folder, "placeholder_file": placeholder}

# ── Rename file ───────────────────────────────────────────────────────────────

class RenameBody(BaseModel):
    new_filename: str

@router.patch("/{project_id}/files/{file_id}/rename")
async def rename_file(project_id: str, file_id: str, body: RenameBody,
                      current=Depends(get_current_user), db=Depends(get_db)):
    await _assert_member(project_id, current["sub"], db)
    new_name = _sanitize_rel_path(body.new_filename)
    now = datetime.utcnow().isoformat()
    try:
        await db.execute(
            "UPDATE workspace_files SET filename=?, updated_at=? WHERE id=? AND project_id=?",
            (new_name, now, file_id, project_id)
        )
        await db.commit()
    except Exception:
        raise HTTPException(status_code=400, detail="Target filename already exists")
    return {"ok": True, "filename": new_name}

# ── File CRUD ─────────────────────────────────────────────────────────────────

@router.get("/{project_id}/files")
async def list_files(project_id: str, current=Depends(get_current_user), db=Depends(get_db)):
    await _assert_member(project_id, current["sub"], db)
    async with db.execute(
        "SELECT id, filename, language, created_by, created_at, updated_at FROM workspace_files WHERE project_id=? ORDER BY filename ASC",
        (project_id,)
    ) as cur:
        rows = await cur.fetchall()

    # Also return tier info so frontend can show limits
    tier   = await _get_user_tier(current["sub"], db)
    limits = TIER_LIMITS[tier]
    return {
        "files": [dict(r) for r in rows],
        "tier": tier,
        "file_count": len(rows),
        "max_files": limits["max_files"],
        "max_kb": limits["max_bytes"] // 1024,
    }

@router.get("/{project_id}/files/{file_id}")
async def get_file(project_id: str, file_id: str, current=Depends(get_current_user), db=Depends(get_db)):
    await _assert_member(project_id, current["sub"], db)
    async with db.execute(
        "SELECT * FROM workspace_files WHERE id=? AND project_id=?",
        (file_id, project_id)
    ) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="File not found")
    return dict(row)

@router.post("/{project_id}/files")
async def create_file(project_id: str, body: CreateFileRequest, current=Depends(get_current_user), db=Depends(get_db)):
    await _assert_member(project_id, current["sub"], db)

    # Validate & sanitize filename (prevents path traversal)
    body.filename = _sanitize_rel_path(body.filename)

    # Check tier limits
    await _check_file_limits(project_id, current["sub"], body.content, db)

    file_id = str(uuid.uuid4())
    lang    = body.language or _detect_language(body.filename)
    try:
        await db.execute(
            "INSERT INTO workspace_files (id, project_id, filename, content, language, created_by) VALUES (?,?,?,?,?,?)",
            (file_id, project_id, body.filename, body.content, lang, current["sub"])
        )
        if body.content:
            await _save_version(file_id, project_id, body.content, current["sub"], "Initial content", db)
        await db.commit()
    except Exception:
        raise HTTPException(status_code=400, detail="Filename already exists in this project")

    tier   = await _get_user_tier(current["sub"], db)
    limits = TIER_LIMITS[tier]
    async with db.execute("SELECT COUNT(*) as c FROM workspace_files WHERE project_id=?", (project_id,)) as cur:
        count = (await cur.fetchone())["c"]

    return {
        "id": file_id, "filename": body.filename, "language": lang, "content": body.content,
        "file_count": count, "max_files": limits["max_files"], "tier": tier,
    }

@router.put("/{project_id}/files/{file_id}")
async def update_file(project_id: str, file_id: str, body: UpdateFileRequest, current=Depends(get_current_user), db=Depends(get_db)):
    await _assert_member(project_id, current["sub"], db)
    await _check_size_only(current["sub"], body.content, db)

    async with db.execute("SELECT * FROM workspace_files WHERE id=? AND project_id=?", (file_id, project_id)) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="File not found")

    await _save_version(file_id, project_id, row["content"], current["sub"], body.message, db)
    now = datetime.utcnow().isoformat()
    await db.execute("UPDATE workspace_files SET content=?, updated_at=? WHERE id=?", (body.content, now, file_id))
    await db.commit()
    return {"ok": True}

@router.delete("/{project_id}/files/{file_id}")
async def delete_file(project_id: str, file_id: str, current=Depends(get_current_user), db=Depends(get_db)):
    await _assert_member(project_id, current["sub"], db)
    await db.execute("DELETE FROM workspace_files WHERE id=? AND project_id=?", (file_id, project_id))
    await db.commit()
    return {"ok": True}

# ── Tier info endpoint ────────────────────────────────────────────────────────

@router.get("/{project_id}/limits")
async def get_limits(project_id: str, current=Depends(get_current_user), db=Depends(get_db)):
    await _assert_member(project_id, current["sub"], db)
    tier   = await _get_user_tier(current["sub"], db)
    limits = TIER_LIMITS[tier]
    async with db.execute(
        "SELECT COUNT(*) as c FROM workspace_files WHERE project_id=?", (project_id,)
    ) as cur:
        count = (await cur.fetchone())["c"]
    return {
        "tier":       tier,
        "file_count": count,
        "max_files":  limits["max_files"],
        "max_kb":     limits["max_bytes"] // 1024,
        "remaining":  limits["max_files"] - count,
    }

# ── Version history + rollback ────────────────────────────────────────────────

@router.get("/{project_id}/files/{file_id}/versions")
async def get_versions(project_id: str, file_id: str, current=Depends(get_current_user), db=Depends(get_db)):
    await _assert_member(project_id, current["sub"], db)
    async with db.execute(
        "SELECT id, saved_by, message, created_at FROM file_versions WHERE file_id=? AND project_id=? ORDER BY created_at DESC LIMIT 50",
        (file_id, project_id)
    ) as cur:
        rows = await cur.fetchall()
    return [dict(r) for r in rows]

@router.post("/{project_id}/files/{file_id}/rollback/{version_id}")
async def rollback_file(project_id: str, file_id: str, version_id: str, current=Depends(get_current_user), db=Depends(get_db)):
    await _assert_member(project_id, current["sub"], db)
    async with db.execute(
        "SELECT content FROM file_versions WHERE id=? AND file_id=? AND project_id=?",
        (version_id, file_id, project_id)
    ) as cur:
        ver = await cur.fetchone()
    if not ver:
        raise HTTPException(status_code=404, detail="Version not found")

    async with db.execute("SELECT content FROM workspace_files WHERE id=?", (file_id,)) as cur:
        current_row = await cur.fetchone()
    if current_row:
        await _save_version(file_id, project_id, current_row["content"], current["sub"], "Pre-rollback snapshot", db)

    now = datetime.utcnow().isoformat()
    await db.execute("UPDATE workspace_files SET content=?, updated_at=? WHERE id=?", (ver["content"], now, file_id))
    await db.commit()
    return {"ok": True, "restored_content": ver["content"]}

# ── Pending diffs ─────────────────────────────────────────────────────────────

@router.get("/{project_id}/diffs")
async def list_diffs(project_id: str, current=Depends(get_current_user), db=Depends(get_db)):
    await _assert_member(project_id, current["sub"], db)
    async with db.execute(
        "SELECT * FROM pending_diffs WHERE project_id=? AND status='pending' ORDER BY created_at ASC",
        (project_id,)
    ) as cur:
        rows = await cur.fetchall()
    return [dict(r) for r in rows]

@router.post("/{project_id}/diffs/{diff_id}/accept")
async def accept_diff(project_id: str, diff_id: str, current=Depends(get_current_user), db=Depends(get_db)):
    await _assert_member(project_id, current["sub"], db)
    async with db.execute("SELECT * FROM pending_diffs WHERE id=? AND project_id=? AND status='pending'", (diff_id, project_id)) as cur:
        diff = await cur.fetchone()
    if not diff:
        raise HTTPException(status_code=404, detail="Pending diff not found")

    diff = dict(diff)
    now  = datetime.utcnow().isoformat()

    if diff["file_id"]:
        async with db.execute("SELECT content FROM workspace_files WHERE id=?", (diff["file_id"],)) as cur:
            current_file = await cur.fetchone()
        if current_file:
            await _save_version(diff["file_id"], project_id, current_file["content"], "agent", f"Before: {diff['filename']}", db)
        await db.execute("UPDATE workspace_files SET content=?, updated_at=? WHERE id=?", (diff["new_content"], now, diff["file_id"]))
        file_id = diff["file_id"]
    else:
        clean_name = _sanitize_rel_path(diff["filename"])
        async with db.execute(
            "SELECT id, content FROM workspace_files WHERE project_id=? AND filename=?",
            (project_id, clean_name)
        ) as cur:
            existing_file = await cur.fetchone()
        if existing_file:
            await _check_size_only(current["sub"], diff["new_content"], db)
            await _save_version(existing_file["id"], project_id, existing_file["content"], "agent", f"Before: {clean_name}", db)
            await db.execute("UPDATE workspace_files SET content=?, updated_at=? WHERE id=?", (diff["new_content"], now, existing_file["id"]))
            file_id = existing_file["id"]
        else:
            # New file from agent — also check limits
            await _check_file_limits(project_id, current["sub"], diff["new_content"], db)
            file_id = str(uuid.uuid4())
            lang    = _detect_language(clean_name)
            await db.execute(
                "INSERT INTO workspace_files (id, project_id, filename, content, language, created_by) VALUES (?,?,?,?,?,?)",
                (file_id, project_id, clean_name, diff["new_content"], lang, "agent")
            )
            await _save_version(file_id, project_id, diff["new_content"], "agent", "Created by agent", db)

    await db.execute("UPDATE pending_diffs SET status='accepted', resolved_at=? WHERE id=?", (now, diff_id))
    await db.commit()
    return {"ok": True, "file_id": file_id, "filename": diff["filename"], "content": diff["new_content"]}

@router.post("/{project_id}/diffs/{diff_id}/reject")
async def reject_diff(project_id: str, diff_id: str, current=Depends(get_current_user), db=Depends(get_db)):
    await _assert_member(project_id, current["sub"], db)
    async with db.execute(
        "SELECT * FROM pending_diffs WHERE id=? AND project_id=? AND status='pending'",
        (diff_id, project_id),
    ) as cur:
        diff = await cur.fetchone()
    if not diff:
        raise HTTPException(status_code=404, detail="Pending diff not found")

    diff = dict(diff)
    now = datetime.utcnow().isoformat()
    reverted = False
    restored_content = diff["old_content"]

    if diff.get("applied_live"):
        reverted = True
        if diff["old_content"]:
            if diff["file_id"]:
                async with db.execute(
                    "SELECT content FROM workspace_files WHERE id=? AND project_id=?",
                    (diff["file_id"], project_id),
                ) as cur:
                    cur_row = await cur.fetchone()
                if cur_row:
                    await _save_version(
                        diff["file_id"], project_id, cur_row["content"],
                        current["sub"], f"Reverted diff: {diff['filename']}", db,
                    )
                await db.execute(
                    "UPDATE workspace_files SET content=?, updated_at=? WHERE id=? AND project_id=?",
                    (diff["old_content"], now, diff["file_id"], project_id),
                )
        else:
            # Newly created file — delete workspace file on reject
            if diff["file_id"]:
                await db.execute(
                    "DELETE FROM workspace_files WHERE id=? AND project_id=?",
                    (diff["file_id"], project_id),
                )

    await db.execute(
        "UPDATE pending_diffs SET status='rejected', resolved_at=? WHERE id=? AND project_id=?",
        (now, diff_id, project_id)
    )
    await db.commit()
    return {
        "ok": True,
        "reverted": reverted,
        "filename": diff["filename"],
        "file_id": diff["file_id"],
        "content": restored_content,
    }

# ── Project download (ZIP) ────────────────────────────────────────────────────

@router.get("/{project_id}/download")
async def download_project(project_id: str, current=Depends(get_current_user), db=Depends(get_db)):
    await _assert_member(project_id, current["sub"], db)
    async with db.execute("SELECT name FROM projects WHERE id=?", (project_id,)) as cur:
        proj = await cur.fetchone()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    async with db.execute(
        "SELECT filename, content FROM workspace_files WHERE project_id=? ORDER BY filename ASC",
        (project_id,)
    ) as cur:
        files = await cur.fetchall()

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            zf.writestr(f["filename"], f["content"] or "")
    buf.seek(0)

    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in proj["name"])
    return StreamingResponse(
        buf, media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.zip"'}
    )

# ── Agent jobs history ────────────────────────────────────────────────────────

@router.get("/{project_id}/jobs")
async def list_jobs(project_id: str, current=Depends(get_current_user), db=Depends(get_db)):
    await _assert_member(project_id, current["sub"], db)
    async with db.execute(
        """SELECT id, triggered_by, instruction, model, mode, status,
                  plan_json, results_json, state_json, error_message, cancelled,
                  created_at, completed_at
           FROM agent_jobs WHERE project_id=? ORDER BY created_at DESC LIMIT 30""",
        (project_id,)
    ) as cur:
        rows = await cur.fetchall()
    return [dict(r) for r in rows]


class ApprovalResolveRequest(BaseModel):
    approved: bool


@router.post("/{project_id}/jobs/{job_id}/cancel")
async def cancel_agent_job(project_id: str, job_id: str, current=Depends(get_current_user), db=Depends(get_db)):
    await _assert_member(project_id, current["sub"], db)
    async with db.execute(
        "SELECT id, status FROM agent_jobs WHERE id=? AND project_id=?",
        (job_id, project_id),
    ) as cur:
        job = await cur.fetchone()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    from routers.chat import runtime_registry, manager
    runtime_registry.cancel_job(job_id, project_id)
    now = datetime.utcnow().isoformat()
    await db.execute(
        "UPDATE agent_jobs SET status='cancelled', cancelled=1, completed_at=? WHERE id=? AND project_id=?",
        (now, job_id, project_id),
    )
    await db.commit()
    await manager.broadcast_all(project_id, {
        "type": "task_failed",
        "job_id": job_id,
        "reason": "Task cancelled by user",
        "cancelled": True,
        "timestamp": now,
    })
    return {"ok": True, "job_id": job_id, "status": "cancelled"}


@router.get("/{project_id}/approvals")
async def list_approvals(project_id: str, current=Depends(get_current_user), db=Depends(get_db)):
    await _assert_member(project_id, current["sub"], db)
    async with db.execute(
        """SELECT id, job_id, action_type, tool_name, arguments_json, reason, risk_level, status, created_at
           FROM agent_approvals WHERE project_id=? AND status='pending' ORDER BY created_at ASC""",
        (project_id,),
    ) as cur:
        rows = await cur.fetchall()
    return [dict(r) for r in rows]


@router.post("/{project_id}/approvals/{approval_id}/resolve")
async def resolve_approval(
    project_id: str,
    approval_id: str,
    body: ApprovalResolveRequest,
    current=Depends(get_current_user),
    db=Depends(get_db),
):
    await _assert_member(project_id, current["sub"], db)
    async with db.execute(
        "SELECT id, status FROM agent_approvals WHERE id=? AND project_id=?",
        (approval_id, project_id),
    ) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Approval request not found")

    from routers.chat import runtime_registry
    resolved_live = runtime_registry.resolve_approval(approval_id, body.approved)
    new_status = "approved" if body.approved else "rejected"
    await db.execute(
        "UPDATE agent_approvals SET status=?, resolved_at=? WHERE id=? AND project_id=?",
        (new_status, datetime.utcnow().isoformat(), approval_id, project_id),
    )
    await db.commit()
    return {"ok": True, "approval_id": approval_id, "status": new_status, "resolved_live": resolved_live}

# ── Run file ──────────────────────────────────────────────────────────────────

import subprocess, sys, tempfile, os as _os

RUNNABLE = {
    "python": ["python"],
    "javascript": ["node"],
    "typescript": ["npx", "ts-node"],
    "bash": ["bash"],
}

@router.post("/{project_id}/files/{file_id}/run")
async def run_file(project_id: str, file_id: str, current=Depends(get_current_user), db=Depends(get_db)):
    """Execute file content in a sandboxed subprocess. Returns stdout/stderr."""
    await _assert_member(project_id, current["sub"], db)
    async with db.execute("SELECT * FROM workspace_files WHERE id=? AND project_id=?", (file_id, project_id)) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="File not found")

    lang = row["language"]
    if lang not in RUNNABLE:
        raise HTTPException(status_code=400, detail=f"Cannot run {lang} files in browser. Coming in desktop app.")

    cmd = RUNNABLE[lang]
    content = row["content"] or ""

    # Write to temp file
    suffix = {"python": ".py", "javascript": ".js", "bash": ".sh"}.get(lang, ".txt")
    # Detect interactive code patterns
    interactive_patterns = ["input(", "raw_input(", "stdin.read", "getpass(", "while True"]
    is_interactive = any(p in content for p in interactive_patterns)
    if is_interactive:
        return {
            "stdout": "",
            "stderr": (
                "⚠️  This file uses interactive input (input(), while True, etc.)\n\n"
                "The browser runner cannot handle interactive programs — it has no keyboard input.\n\n"
                "To run this file:\n"
                "  1. Download it (↓ button in explorer)\n"
                "  2. Run locally: python todo.py\n\n"
                "🖥  Full interactive terminal is coming in the Yantrik Desktop."
            ),
            "exit_code": 2,
        }

    try:
        with tempfile.TemporaryDirectory(prefix="yantrik_run_") as tmp_dir:
            # Materialize project files safely so multi-file imports work in an isolated dir
            async with db.execute(
                "SELECT filename, content FROM workspace_files WHERE project_id=?",
                (project_id,)
            ) as cur:
                all_files = await cur.fetchall()
            for f_row in all_files:
                try:
                    rel = _sanitize_rel_path(f_row["filename"])
                except HTTPException:
                    continue
                abs_p = _os.path.abspath(_os.path.join(tmp_dir, rel))
                if abs_p.startswith(_os.path.abspath(tmp_dir) + _os.sep):
                    _os.makedirs(_os.path.dirname(abs_p), exist_ok=True)
                    with open(abs_p, "w", encoding="utf-8") as fh:
                        fh.write(f_row["content"] or "")

            target_rel = _sanitize_rel_path(row["filename"])
            target_path = _os.path.abspath(_os.path.join(tmp_dir, target_rel))
            if not target_path.startswith(_os.path.abspath(tmp_dir) + _os.sep):
                raise HTTPException(status_code=400, detail="Invalid file path")

            result = subprocess.run(
                cmd + [target_path],
                capture_output=True, text=True,
                timeout=10,
                cwd=tmp_dir,
                env=_build_sandboxed_env(),
            )
            return {
                "stdout": result.stdout,
                "stderr": result.stderr,
                "exit_code": result.returncode,
            }
    except subprocess.TimeoutExpired:
        return {"stdout": "", "stderr": "⏱ Execution timed out (10s limit)\n\nIf your code needs user input, download and run it locally.", "exit_code": 1}
    except FileNotFoundError:
        return {"stdout": "", "stderr": f"Runtime not found: {cmd[0]} is not installed on the server.", "exit_code": 1}
    except HTTPException:
        raise
    except Exception as e:
        return {"stdout": "", "stderr": str(e), "exit_code": 1}

# ── Terminal (web fallback — disabled by default for multi-tenant safety) ─────

class TerminalCommand(BaseModel):
    command: str

@router.post("/{project_id}/terminal")
async def run_terminal_command(project_id: str, body: TerminalCommand, current=Depends(get_current_user), db=Depends(get_db)):
    """Run a shell command in an isolated temp dir without server secrets (opt-in via ALLOW_WEB_TERMINAL=true)."""
    await _assert_member(project_id, current["sub"], db)

    if _os.getenv("ALLOW_WEB_TERMINAL", "false").lower() != "true":
        raise HTTPException(
            status_code=403,
            detail="Web terminal is disabled on this server for security. Use Yantrik Desktop for local PTY terminal, or set ALLOW_WEB_TERMINAL=true in backend/.env for trusted local development."
        )

    cmd = body.command.strip()
    if not cmd:
        raise HTTPException(status_code=400, detail="Empty command")

    # Block dangerous commands
    blocked = ["rm -rf /", "mkfs", "dd if=", ":(){", "fork bomb"]
    if any(b in cmd.lower() for b in blocked):
        return {"stdout": "", "stderr": "⚠️ This command is blocked for safety.", "exit_code": 1}

    try:
        shell = sys.platform == "win32"
        with tempfile.TemporaryDirectory(prefix="yantrik_term_") as tmp_dir:
            result = subprocess.run(
                cmd if shell else cmd.split(),
                capture_output=True, text=True,
                timeout=15,
                cwd=tmp_dir,
                env=_build_sandboxed_env(),
                shell=shell,
            )
            return {
                "stdout": result.stdout,
                "stderr": result.stderr,
                "exit_code": result.returncode,
            }
    except subprocess.TimeoutExpired:
        return {"stdout": "", "stderr": "⏱ Command timed out (15s limit)", "exit_code": 1}
    except FileNotFoundError:
        return {"stdout": "", "stderr": f"Command not found: {cmd.split()[0]}", "exit_code": 127}
    except Exception as e:
        return {"stdout": "", "stderr": str(e), "exit_code": 1}

# ── External file sync (from Desktop file watcher) ────────────────────────────

class SyncFileRequest(BaseModel):
    filename: str
    content: str

@router.post("/{project_id}/sync-file")
async def sync_external_file(project_id: str, body: SyncFileRequest, current=Depends(get_current_user), db=Depends(get_db)):
    """
    Sync a file from the local filesystem (changed by external tools like npm/git)
    into the database. Creates new file if not exists, updates if exists.
    """
    await _assert_member(project_id, current["sub"], db)
    clean_name = _sanitize_rel_path(body.filename)

    # Check size limits
    await _check_size_only(current["sub"], body.content, db)

    # Check if file already exists
    async with db.execute(
        "SELECT id, content FROM workspace_files WHERE project_id=? AND filename=?",
        (project_id, clean_name)
    ) as cur:
        existing = await cur.fetchone()

    if existing:
        # Update existing file - save version first
        if existing["content"] != body.content:
            await _save_version(existing["id"], project_id, existing["content"], "system", "External sync", db)
            now = datetime.utcnow().isoformat()
            await db.execute(
                "UPDATE workspace_files SET content=?, updated_at=? WHERE id=?",
                (body.content, now, existing["id"])
            )
            await db.commit()
            return {"ok": True, "action": "updated", "file_id": existing["id"]}
        return {"ok": True, "action": "unchanged", "file_id": existing["id"]}
    else:
        # Create new file
        await _check_file_limits(project_id, current["sub"], body.content, db)
        file_id = str(uuid.uuid4())
        lang = _detect_language(clean_name)
        await db.execute(
            "INSERT INTO workspace_files (id, project_id, filename, content, language, created_by) VALUES (?,?,?,?,?,?)",
            (file_id, project_id, clean_name, body.content, lang, "system")
        )
        await _save_version(file_id, project_id, body.content, "system", "External sync", db)
        await db.commit()
        return {"ok": True, "action": "created", "file_id": file_id}

@router.delete("/{project_id}/sync-file")
async def delete_external_file(project_id: str, filename: str, current=Depends(get_current_user), db=Depends(get_db)):
    """
    Delete a file from the database when it's deleted from the local filesystem.
    """
    await _assert_member(project_id, current["sub"], db)
    clean_name = _sanitize_rel_path(filename)

    await db.execute(
        "DELETE FROM workspace_files WHERE project_id=? AND filename=?",
        (project_id, clean_name)
    )
    await db.commit()
    return {"ok": True}
