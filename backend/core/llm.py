"""
Universal LLM caller.
Routes to Groq / OpenAI / Anthropic / Google / Ollama based on model_id.
Retrieves user's encrypted API key from DB when needed.
Supports both single-turn completions (`call_llm`) and structured multi-turn
tool calling (`call_llm_with_tools`).
"""
import copy
import json
import re
import uuid
import aiosqlite
from typing import Any

from core.database import DB_PATH
from core.encryption import decrypt
from core.models import get_provider, is_groq_chat_model, groq_model_sort_key


async def _get_user_key(user_id: str, provider: str) -> str | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT key_value FROM user_api_keys WHERE user_id=? AND provider=?",
            (user_id, provider)
        ) as cur:
            row = await cur.fetchone()
    if not row:
        return None
    try:
        return decrypt(row["key_value"])
    except Exception:
        return None


async def _get_ollama_url(user_id: str) -> str:
    url = await _get_user_key(user_id, "ollama_url")
    return url or "http://localhost:11434"


def _parse_json_args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        raw = raw.strip()
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {"value": parsed}
        except Exception:
            return {}
    return {}


def _extract_fallback_tool_calls(text: str) -> tuple[str, list[dict[str, Any]]]:
    """
    Fallback parser for local/open-weight models that emit a JSON tool call block
    such as {"tool": "read_file", "arguments": {"path": "main.py"}} in content.
    """
    if not text:
        return "", []
    cleaned = text.strip()
    m = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", cleaned)
    candidate = m.group(1) if m else (cleaned if cleaned.startswith("{") and cleaned.endswith("}") else "")
    if not candidate:
        return text, []
    try:
        obj = json.loads(candidate)
        if isinstance(obj, dict) and ("tool" in obj or "name" in obj):
            tool_name = str(obj.get("tool") or obj.get("name"))
            args = obj.get("arguments") or obj.get("args") or {}
            if isinstance(args, dict):
                return "", [{"id": f"call_{uuid.uuid4().hex[:8]}", "name": tool_name, "arguments": args}]
    except Exception:
        pass
    return text, []


def _to_openai_messages(system: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for m in messages:
        role = m.get("role", "user")
        if role == "assistant" and m.get("tool_calls"):
            out.append({
                "role": "assistant",
                "content": m.get("content") or "",
                "tool_calls": [
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {
                            "name": tc["name"],
                            "arguments": json.dumps(tc.get("arguments", {})),
                        },
                    }
                    for tc in m["tool_calls"]
                ],
            })
        elif role == "tool":
            out.append({
                "role": "tool",
                "tool_call_id": m.get("tool_call_id", ""),
                "content": str(m.get("content", "")),
            })
        else:
            out.append({"role": role, "content": str(m.get("content", ""))})
    return out


def _to_openai_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["parameters"],
            },
        }
        for t in tools
    ]


def _sanitize_gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Simplify JSON schema constructs (e.g., oneOf) not supported by older google-generativeai."""
    s = copy.deepcopy(schema)
    props = s.get("properties", {})
    for prop in props.values():
        if isinstance(prop, dict) and "oneOf" in prop:
            desc = prop.get("description", "")
            prop.clear()
            prop["type"] = "string"
            prop["description"] = desc
    return s


async def call_llm(
    model_id: str,
    messages: list,
    system: str,
    user_id: str,
    max_tokens: int = 1024,
    temperature: float = 0.7,
) -> str:
    provider = get_provider(model_id)

    # ── Groq ──────────────────────────────────────────────────────
    if provider == "groq":
        from groq import AsyncGroq
        import httpx
        key = await _get_user_key(user_id, "groq")
        if not key:
            return "⚠️ No Groq API key found. Add your free Groq key in Profile → API Keys (console.groq.com)."
        client = AsyncGroq(api_key=key)
        try:
            resp = await client.chat.completions.create(
                model=model_id,
                messages=[{"role": "system", "content": system}] + messages,
                max_tokens=max_tokens,
                temperature=temperature,
            )
            return resp.choices[0].message.content or ""
        except Exception as exc:
            if model_id == "llama-3.3-70b-versatile" and "model_not_found" in str(exc):
                async with httpx.AsyncClient(timeout=8) as http_client:
                    r = await http_client.get(
                        "https://api.groq.com/openai/v1/models",
                        headers={"Authorization": f"Bearer {key}"},
                    )
                if r.status_code == 200:
                    chat_ids = sorted(
                        (m["id"] for m in r.json().get("data", []) if is_groq_chat_model(m["id"])),
                        key=groq_model_sort_key,
                    )
                    if chat_ids:
                        resp = await client.chat.completions.create(
                            model=chat_ids[0],
                            messages=[{"role": "system", "content": system}] + messages,
                            max_tokens=max_tokens,
                            temperature=temperature,
                        )
                        return resp.choices[0].message.content or ""
            raise

    # ── OpenAI ────────────────────────────────────────────────────
    elif provider == "openai":
        from openai import AsyncOpenAI
        key = await _get_user_key(user_id, "openai")
        if not key:
            return "⚠️ No OpenAI API key found. Add it in Profile → API Keys."
        client = AsyncOpenAI(api_key=key)
        resp = await client.chat.completions.create(
            model=model_id,
            messages=[{"role": "system", "content": system}] + messages,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        return resp.choices[0].message.content or ""

    # ── Anthropic ─────────────────────────────────────────────────
    elif provider == "anthropic":
        import anthropic
        key = await _get_user_key(user_id, "anthropic")
        if not key:
            return "⚠️ No Anthropic API key found. Add it in Profile → API Keys."
        client = anthropic.AsyncAnthropic(api_key=key, timeout=45.0, max_retries=1)
        resp = await client.messages.create(
            model=model_id,
            system=system,
            messages=messages,
            max_tokens=max_tokens,
        )
        return resp.content[0].text

    # ── Google Gemini ─────────────────────────────────────────────
    elif provider == "google":
        import google.generativeai as genai
        key = await _get_user_key(user_id, "google")
        if not key:
            return "⚠️ No Google API key found. Add it in Profile → API Keys."
        genai.configure(api_key=key)
        model = genai.GenerativeModel(model_id, system_instruction=system)
        gemini_msgs = []
        for m in messages:
            role = "user" if m["role"] == "user" else "model"
            gemini_msgs.append({"role": role, "parts": [m["content"]]})
        resp = await model.generate_content_async(gemini_msgs)
        return resp.text

    # ── Ollama ────────────────────────────────────────────────────
    elif provider == "ollama":
        import httpx
        base_url = await _get_ollama_url(user_id)
        ollama_model = model_id.replace("ollama/", "")
        full_messages = [{"role": "system", "content": system}] + messages
        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(f"{base_url}/api/chat", json={
                "model": ollama_model,
                "messages": full_messages,
                "stream": False,
            })
            data = resp.json()
            return data.get("message", {}).get("content", "⚠️ Empty response from Ollama")

    return f"⚠️ Unknown provider: {provider}"


async def call_llm_with_tools(
    model_id: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    system: str,
    user_id: str,
    max_tokens: int = 2048,
    temperature: float = 0.2,
) -> dict[str, Any]:
    """
    Provider-agnostic structured tool-calling request.

    Returns normalized dict:
      {
        "content": str,
        "tool_calls": [{"id": str, "name": str, "arguments": dict}],
        "usage": {"input_tokens": int, "output_tokens": int, "total_tokens": int},
      }
    """
    provider = get_provider(model_id)

    # ── Groq / OpenAI (OpenAI-compatible tool calling) ────────────
    if provider in ("groq", "openai"):
        import httpx
        if provider == "groq":
            from groq import AsyncGroq
            key = await _get_user_key(user_id, "groq")
            if not key:
                raise ValueError("No Groq API key found. Add it in Profile → API Keys.")
            client = AsyncGroq(api_key=key, timeout=45.0, max_retries=1)
        else:
            from openai import AsyncOpenAI
            key = await _get_user_key(user_id, "openai")
            if not key:
                raise ValueError("No OpenAI API key found. Add it in Profile → API Keys.")
            client = AsyncOpenAI(api_key=key, timeout=45.0, max_retries=1)

        oai_messages = _to_openai_messages(system, messages)
        oai_tools = _to_openai_tools(tools) if tools else None
        kwargs: dict[str, Any] = {
            "model": model_id,
            "messages": oai_messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if oai_tools:
            kwargs["tools"] = oai_tools
            kwargs["tool_choice"] = "auto"

        try:
            resp = await client.chat.completions.create(**kwargs)
        except Exception as exc:
            err_str = str(exc)
            if provider == "groq" and model_id == "llama-3.3-70b-versatile" and "model_not_found" in err_str:
                async with httpx.AsyncClient(timeout=8) as http_client:
                    r = await http_client.get(
                        "https://api.groq.com/openai/v1/models",
                        headers={"Authorization": f"Bearer {key}"},
                    )
                if r.status_code == 200:
                    chat_ids = sorted(
                        (m["id"] for m in r.json().get("data", []) if is_groq_chat_model(m["id"])),
                        key=groq_model_sort_key,
                    )
                    if chat_ids:
                        kwargs["model"] = chat_ids[0]
                        resp = await client.chat.completions.create(**kwargs)
                    else:
                        raise
                else:
                    raise
            elif provider == "groq" and "tool_use_failed" in err_str:
                # Some open-weight Groq models occasionally misformat tool JSON; retry once cleanly
                kwargs["temperature"] = 0.0
                resp = await client.chat.completions.create(**kwargs)
            else:
                raise

        msg = resp.choices[0].message
        content = msg.content or ""
        tool_calls = []
        for tc in getattr(msg, "tool_calls", None) or []:
            tool_calls.append({
                "id": getattr(tc, "id", None) or f"call_{uuid.uuid4().hex[:8]}",
                "name": tc.function.name,
                "arguments": _parse_json_args(tc.function.arguments),
            })
        if not tool_calls and content:
            content, tool_calls = _extract_fallback_tool_calls(content)

        usage_obj = getattr(resp, "usage", None)
        in_tok = int(getattr(usage_obj, "prompt_tokens", 0) or 0)
        out_tok = int(getattr(usage_obj, "completion_tokens", 0) or 0)
        return {
            "content": content,
            "tool_calls": tool_calls,
            "usage": {
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "total_tokens": int(getattr(usage_obj, "total_tokens", in_tok + out_tok) or (in_tok + out_tok)),
            },
        }

    # ── Anthropic ─────────────────────────────────────────────────
    if provider == "anthropic":
        import anthropic
        key = await _get_user_key(user_id, "anthropic")
        if not key:
            raise ValueError("No Anthropic API key found. Add it in Profile → API Keys.")
        client = anthropic.AsyncAnthropic(api_key=key, timeout=45.0, max_retries=1)

        ant_tools = [
            {
                "name": t["name"],
                "description": t["description"],
                "input_schema": t["parameters"],
            }
            for t in tools
        ]
        ant_messages: list[dict[str, Any]] = []
        for m in messages:
            role = m.get("role", "user")
            if role == "assistant" and m.get("tool_calls"):
                blocks: list[dict[str, Any]] = []
                if m.get("content"):
                    blocks.append({"type": "text", "text": m["content"]})
                for tc in m["tool_calls"]:
                    blocks.append({
                        "type": "tool_use",
                        "id": tc["id"],
                        "name": tc["name"],
                        "input": tc.get("arguments", {}),
                    })
                ant_messages.append({"role": "assistant", "content": blocks})
            elif role == "tool":
                block = {
                    "type": "tool_result",
                    "tool_use_id": m.get("tool_call_id", ""),
                    "content": str(m.get("content", "")),
                }
                if ant_messages and ant_messages[-1]["role"] == "user" and isinstance(ant_messages[-1]["content"], list):
                    ant_messages[-1]["content"].append(block)
                else:
                    ant_messages.append({"role": "user", "content": [block]})
            else:
                ant_messages.append({"role": role, "content": str(m.get("content", ""))})

        resp = await client.messages.create(
            model=model_id,
            system=system,
            messages=ant_messages,
            tools=ant_tools,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        text_parts: list[str] = []
        tool_calls = []
        for blk in resp.content:
            btype = getattr(blk, "type", None)
            if btype == "text":
                text_parts.append(blk.text)
            elif btype == "tool_use":
                tool_calls.append({
                    "id": blk.id,
                    "name": blk.name,
                    "arguments": dict(blk.input or {}),
                })
        in_tok = int(getattr(resp.usage, "input_tokens", 0) or 0)
        out_tok = int(getattr(resp.usage, "output_tokens", 0) or 0)
        return {
            "content": "\n".join(text_parts),
            "tool_calls": tool_calls,
            "usage": {"input_tokens": in_tok, "output_tokens": out_tok, "total_tokens": in_tok + out_tok},
        }

    # ── Google Gemini ─────────────────────────────────────────────
    if provider == "google":
        import google.generativeai as genai
        key = await _get_user_key(user_id, "google")
        if not key:
            raise ValueError("No Google API key found. Add it in Profile → API Keys.")
        genai.configure(api_key=key)

        func_decls = [
            {
                "name": t["name"],
                "description": t["description"],
                "parameters": _sanitize_gemini_schema(t["parameters"]),
            }
            for t in tools
        ]
        model = genai.GenerativeModel(
            model_id,
            system_instruction=system,
            tools=[{"function_declarations": func_decls}] if func_decls else None,
        )
        gemini_msgs = []
        for m in messages:
            role = m.get("role", "user")
            if role == "tool":
                gemini_msgs.append({
                    "role": "user",
                    "parts": [f"Tool `{m.get('name', '')}` output:\n{m.get('content', '')}"],
                })
            elif role == "assistant":
                txt = m.get("content") or ""
                if m.get("tool_calls"):
                    calls_txt = ", ".join(f"{tc['name']}({json.dumps(tc.get('arguments', {}))})" for tc in m["tool_calls"])
                    txt = (txt + "\n" + f"Called tools: {calls_txt}").strip()
                gemini_msgs.append({"role": "model", "parts": [txt or "Calling tool..."]})
            else:
                gemini_msgs.append({"role": "user", "parts": [str(m.get("content", ""))]})

        resp = await model.generate_content_async(gemini_msgs)
        text_parts = []
        tool_calls = []
        for cand in getattr(resp, "candidates", []) or []:
            for part in getattr(cand.content, "parts", []) or []:
                fc = getattr(part, "function_call", None)
                if fc and getattr(fc, "name", None):
                    tool_calls.append({
                        "id": f"call_{uuid.uuid4().hex[:8]}",
                        "name": fc.name,
                        "arguments": dict(fc.args or {}),
                    })
                elif getattr(part, "text", None):
                    text_parts.append(part.text)
        content = "\n".join(text_parts)
        if not tool_calls and content:
            content, tool_calls = _extract_fallback_tool_calls(content)
        return {
            "content": content,
            "tool_calls": tool_calls,
            "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
        }

    # ── Ollama ────────────────────────────────────────────────────
    if provider == "ollama":
        import httpx
        base_url = await _get_ollama_url(user_id)
        ollama_model = model_id.replace("ollama/", "")
        payload = {
            "model": ollama_model,
            "messages": _to_openai_messages(system, messages),
            "tools": _to_openai_tools(tools),
            "stream": False,
        }
        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(f"{base_url}/api/chat", json=payload)
            data = resp.json()
        msg = data.get("message", {})
        content = msg.get("content", "") or ""
        tool_calls = []
        for tc in msg.get("tool_calls", []) or []:
            fn = tc.get("function", {})
            tool_calls.append({
                "id": tc.get("id") or f"call_{uuid.uuid4().hex[:8]}",
                "name": fn.get("name", ""),
                "arguments": _parse_json_args(fn.get("arguments", {})),
            })
        if not tool_calls and content:
            content, tool_calls = _extract_fallback_tool_calls(content)
        in_tok = int(data.get("prompt_eval_count", 0) or 0)
        out_tok = int(data.get("eval_count", 0) or 0)
        return {
            "content": content,
            "tool_calls": tool_calls,
            "usage": {"input_tokens": in_tok, "output_tokens": out_tok, "total_tokens": in_tok + out_tok},
        }

    raise ValueError(f"Unknown provider: {provider}")
