"""Optional: translate overseas headlines with the configured model (each title is translated once, then cached)."""
import json
import time

from . import analysis, llm
from .util import log

LANG_NAME = {"zh": "Simplified Chinese", "en": "English", "ja": "Japanese", "ko": "Korean"}


def enabled(cfg):
    v = cfg["translate"].get("enabled", "auto")
    if isinstance(v, str) and v.lower() == "auto":
        return llm.available(cfg)
    return bool(v) and llm.available(cfg)


def pending(con, cfg):
    target = cfg["translate"].get("target") or "zh"
    titles = []
    for key in analysis.board_keys(con, "global", ["trend", "media"]):
        _, rows = analysis.latest(con, key)
        titles += [r["title"] for r in rows if r["title"]]
    seen, out = set(), []
    for t in titles:
        if t in seen:
            continue
        seen.add(t)
        if not con.execute("SELECT 1 FROM translations WHERE src = ? AND lang = ?", (t, target)).fetchone():
            out.append(t)
    return out


def translate_batch(cfg, titles, target):
    system = (f"Translate each headline or trending term into {LANG_NAME.get(target, target)}. "
              "Keep names recognisable; keep it short, like a headline. Return only a JSON array of strings, "
              "same length and order as the input.")
    reply = llm.chat(cfg, system, json.dumps(titles, ensure_ascii=False))
    arr = llm.extract_json(reply)
    if not isinstance(arr, list) or len(arr) != len(titles):
        raise llm.LLMError(f"translation returned {len(arr) if isinstance(arr, list) else 'no'} items for {len(titles)}")
    return [str(x).strip() for x in arr]


def tick(con, cfg, force=False):
    if not enabled(cfg):
        return 0
    from . import store
    if not force and time.time() - int(store.get_meta(con, "translate_last", 0)) < 600:
        return 0
    store.set_meta(con, "translate_last", int(time.time()))
    target = cfg["translate"].get("target") or "zh"
    todo = pending(con, cfg)[: int(cfg["translate"].get("max_per_round") or 200)]
    bs = max(5, int(cfg["translate"].get("batch") or 30))
    done = 0
    for i in range(0, len(todo), bs):
        chunk = todo[i:i + bs]
        try:
            out = translate_batch(cfg, chunk, target)
        except llm.LLMError as e:
            log(f"translate: {e}")
            break
        now = int(time.time())
        with con:
            for src, dst in zip(chunk, out):
                if dst:
                    con.execute("INSERT OR REPLACE INTO translations VALUES (?,?,?,?)", (src, target, dst, now))
        done += len(chunk)
    if done:
        log(f"translate: {done} overseas titles")
    return done
