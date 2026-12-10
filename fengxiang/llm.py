"""Model access over plain HTTPS (no SDK needed).

provider: openai     -> any OpenAI-compatible /chat/completions endpoint
                        (OpenAI, DeepSeek, Moonshot, Qwen/DashScope, OpenRouter, Ollama, LM Studio, vLLM ...)
provider: anthropic  -> Anthropic Messages API (Claude)
"""
import json
import os
import urllib.error
import urllib.request

DEFAULTS = {
    "openai": {"base_url": "https://api.openai.com/v1", "model": "gpt-5-mini", "env": "OPENAI_API_KEY"},
    "anthropic": {"base_url": "https://api.anthropic.com", "model": "claude-sonnet-5-5", "env": "ANTHROPIC_API_KEY"},
}


class LLMError(RuntimeError):
    pass


def settings(cfg):
    c = cfg["llm"]
    provider = (c.get("provider") or "openai").lower()
    if provider not in DEFAULTS:
        raise LLMError(f"unknown llm.provider {provider!r} (use openai or anthropic)")
    d = DEFAULTS[provider]
    base = (c.get("base_url") or d["base_url"]).rstrip("/")
    key = c.get("api_key") or os.environ.get("FENGXIANG_LLM_API_KEY") or os.environ.get(d["env"]) or ""
    return {"provider": provider, "base_url": base, "model": c.get("model") or d["model"], "api_key": key,
            "max_tokens": int(c.get("max_tokens") or 16000), "timeout": int(c.get("timeout") or 300)}


def is_local(url):
    return any(h in url for h in ("://localhost", "://127.0.0.1", "://0.0.0.0", "://[::1]", "://host.docker.internal"))


def available(cfg):
    """True when a model is usable: a key is set, or base_url points at a local server (Ollama etc.)."""
    try:
        s = settings(cfg)
    except LLMError:
        return False
    return bool(s["api_key"]) or (bool(cfg["llm"].get("base_url")) and is_local(s["base_url"]))


def describe(cfg):
    s = settings(cfg)
    return f"{s['provider']} · {s['model']} · {s['base_url']}"


def _post(url, body, headers, timeout, proxy):
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=dict(headers, **{"Content-Type": "application/json"}))
    handlers = []
    if is_local(url):
        handlers.append(urllib.request.ProxyHandler({}))
    elif proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    try:
        with urllib.request.build_opener(*handlers).open(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:500]
        raise LLMError(f"HTTP {e.code} from {url}: {detail}") from None
    except urllib.error.URLError as e:
        raise LLMError(f"cannot reach {url}: {e.reason}") from None


def chat(cfg, system, user, max_tokens=None):
    """One request, returns the reply text. Raises LLMError with a readable message."""
    s = settings(cfg)
    if not available(cfg):
        raise LLMError("no model configured: set FENGXIANG_LLM_API_KEY (or OPENAI_API_KEY / ANTHROPIC_API_KEY) "
                       "or point llm.base_url at a local server such as Ollama")
    n = cfg["network"]
    proxy = n.get("proxy_overseas") or n.get("proxy") or ""
    mt = int(max_tokens or s["max_tokens"])
    if s["provider"] == "anthropic":
        body = {"model": s["model"], "max_tokens": mt, "system": system,
                "messages": [{"role": "user", "content": user}]}
        r = _post(s["base_url"] + "/v1/messages", body,
                  {"x-api-key": s["api_key"], "anthropic-version": "2023-06-01"}, s["timeout"], proxy)
        if r.get("stop_reason") == "refusal":
            raise LLMError("the model declined this request (stop_reason=refusal)")
        text = "".join(b.get("text", "") for b in r.get("content") or [] if b.get("type") == "text")
        if r.get("stop_reason") == "max_tokens":
            text += "\n\n(…output cut at llm.max_tokens)"
    else:
        body = {"model": s["model"], "messages": [{"role": "system", "content": system},
                                                   {"role": "user", "content": user}]}
        # Newer OpenAI models want max_completion_tokens; most compatible servers still read max_tokens.
        official = "api.openai.com" in s["base_url"]
        body["max_completion_tokens" if official else "max_tokens"] = mt
        if official and s["model"].startswith(("gpt-5", "o3", "o4")):
            body["reasoning_effort"] = "low"     # reasoning models: keep hidden reasoning from eating the token budget
        body.update(cfg["llm"].get("extra_body") or {})
        headers = {"Authorization": f"Bearer {s['api_key']}"} if s["api_key"] else {}
        r = _post(s["base_url"] + "/chat/completions", body, headers, s["timeout"], proxy)
        try:
            ch = r["choices"][0]
            text = ch["message"].get("content") or ""
        except (KeyError, IndexError, TypeError):
            raise LLMError(f"unexpected reply: {json.dumps(r)[:300]}") from None
        if not text.strip() and ch.get("finish_reason") == "length":
            raise LLMError("the reply hit llm.max_tokens before any text (reasoning models: raise max_tokens)")
    if not text.strip():
        raise LLMError("the model returned an empty reply")
    return text


def extract_json(text):
    """Pull the first JSON object/array out of a model reply (tolerates ```json fences and chatter)."""
    t = text.strip()
    if "```" in t:
        parts = t.split("```")
        for p in parts[1::2]:
            p = p[4:] if p.lower().startswith("json") else p
            try:
                return json.loads(p.strip())
            except ValueError:
                continue
    for open_, close in (("{", "}"), ("[", "]")):
        i, j = t.find(open_), t.rfind(close)
        if i >= 0 and j > i:
            try:
                return json.loads(t[i:j + 1])
            except ValueError:
                continue
    raise LLMError("could not find JSON in the model reply")
