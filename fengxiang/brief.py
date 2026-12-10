"""AI opportunity brief: leads -> the model picks what to dig into -> public follow-up searches -> written brief.

Step 1  build the leads package from the warehouse (analysis.leads)
Step 2  the model picks up to N follow-up queries (JSON)
Step 3  for each query: search suggestions on Douyin/Bilibili/Baidu/Zhihu + Bilibili search (most played, newest)
Step 4  the model writes the brief in Markdown; saved as .md + .html under brief.output_dir
"""
import html
import os
import re
import time

from . import analysis, llm, store
from .sources import cn
from .util import fmt, log, w10k

PERSONA = {
    "zh": "一个用 AI 和剪辑软件做短视频的小团队，主要发抖音和 B站，没有真人出镜和实拍能力，账号还小，"
          "所以特别看重“小号也能起量”的题材。不做时政、灾难事故、明星八卦本身。",
    "en": "A small team making short videos with AI tools and editing software, publishing on Douyin and Bilibili. "
          "No on-camera talent or live shooting; small accounts, so topics where small accounts can break through matter most. "
          "We avoid politics, disasters and celebrity gossip itself.",
}

DIG_PROMPT = {
    "zh": """你是一名内容趋势调查员。下面是此刻的全网热榜线索包，以及使用者的情况。
热榜只是线索。请挑出最值得顺着往下查的 {n} 个方向，每个方向给一个适合拿去搜索的中文短词（2–8 个字，像真人会在抖音/B站搜索框里输入的词）。
优先：和使用者能力贴得上的 > 全网级大事件里能用使用者的形式讲的 > 只在一个平台上热的新玩法/新模板 > 音乐。
只输出 JSON，不要别的文字：{{"queries": [{{"q": "搜索词", "why": "为什么值得查（一句话）"}}]}}""",
    "en": """You are a content-trend researcher. Below is the current leads package from trending charts, plus who the user is.
Charts are only leads. Pick the {n} directions most worth digging into; for each give one short search query
(in the language people would type on Bilibili/Douyin — usually Chinese — 2-8 characters/words).
Prefer: fits the user's abilities > nationwide events the user can cover in their format > new formats/templates hot on one platform > music.
Output JSON only: {{"queries": [{{"q": "query", "why": "one sentence"}}]}}""",
}

WRITE_PROMPT = {
    "zh": """你是一名内容趋势调查员，为下面这位使用者写一份「商机简报」。热榜只是线索，你要给出“现在该做什么”的判断。
规则：
- 数字只用材料里给的，不估算、不编造；没查到就写没查到。引用作品时写：标题｜作者｜数据｜[链接](网址)。
- 不推荐时政、灾难事故、涉及伤亡/未成年人的内容，即使很热也只在“正在热但不建议碰”里一行带过。
- 写给不懂技术的人看，用简体中文 Markdown，不要出现命令、文件名、英文缩写，不要提“线索包”或它的章节编号；材料里的英文数据说明（published、plays 等）要改写成中文。
结构：
# 商机简报 · {when}
## 一句话结论
## 机会 1：<一句话说清做什么>
- **现在发生了什么**（带数字和时间）
- **查到的**（联想词、头部作品、近况，各带例子）
- **空档在哪**
- **建议怎么做**（平台、时长、形式、2–3 个标题方向）
- **时间窗口**（还能做多久，凭什么）
- **风险**
- **把握**：高 / 中 / 低，以及为什么
（3–5 个机会，按值得做的程度排序）
## 查过但不建议做的
## 正在热但不建议碰的
## 热门配乐
## 这次没查清的""",
    "en": """You are a content-trend researcher writing an "opportunity brief" for the user below. Charts are only leads;
your job is a judgement on what to make now.
Rules:
- Only use numbers present in the material; never estimate or invent. If something was not found, say so.
  Cite works as: title | creator | numbers | [link](url).
- Do not recommend politics, disasters, or content involving casualties/minors, however hot; mention them in one line at most.
- Do not mention the leads package or its section numbers.
- Write for a non-technical reader, in English Markdown (keep original Chinese titles as they are, add a short translation).
Structure:
# Opportunity brief · {when}
## Bottom line
## Opportunity 1: <what to make, one sentence>
- **What is happening** (numbers and times)
- **What we found** (related searches, top works, recent momentum, with examples)
- **The gap**
- **How to do it** (platform, length, format, 2-3 title ideas)
- **Window** (how long it stays open, and why)
- **Risks**
- **Confidence**: high / medium / low, and why
(3-5 opportunities, best first)
## Looked at, not recommended
## Hot but best avoided
## Trending music
## Not resolved this time""",
}


def lang(cfg):
    return "en" if str(cfg["brief"].get("language") or "zh").lower().startswith("en") else "zh"


def enabled(cfg):
    v = cfg["brief"].get("enabled", "auto")
    if isinstance(v, str) and v.lower() == "auto":
        return llm.available(cfg)
    return bool(v) and llm.available(cfg)


def dig(con, queries, zh=True):
    """Public follow-up searches for each query. Returns a text block for the model."""
    out = []
    now = int(time.time())
    for item in queries:
        q = str(item.get("q") or "").strip()
        if not q:
            continue
        out.append(f"\n### Query: {q}  (why: {item.get('why', '')})")
        sug = cn.suggestions(q)
        for p in ("douyin", "bilibili", "baidu", "zhihu"):
            if sug.get(p):
                out.append(f"- {p} search suggestions: " + "; ".join(sug[p]))
        for order, label in (("click", "most played of all time"), ("pubdate", "newest uploads")):
            try:
                rows = cn.bili_search(con, q, order)
            except Exception as e:  # noqa: BLE001
                out.append(f"- Bilibili search ({label}) failed: {type(e).__name__}")
                continue
            out.append(f"- Bilibili search, {label}:")
            for r in rows[:8]:
                age = f"{(now - r['published_at']) / 86400:.0f}d ago" if r.get("published_at") else "?"
                out.append(f"  - {r['title']} | {r['author']} | plays {w10k(r['plays'], zh)} likes {w10k(r['likes'], zh)} "
                           f"favs {w10k(r['collects'], zh)} | {age} | {r['duration_s']}s | {r['url']}")
            time.sleep(1)
    return "\n".join(out)


def generate(con, cfg, progress=log):
    """Run the whole pipeline once. Returns dict with paths."""
    L = lang(cfg)
    zh = L == "zh"
    persona = (cfg["brief"].get("persona") or "").strip() or PERSONA[L]
    leads = analysis.leads(con, cfg, zh=zh)
    if leads.count("\n- ") < 5:
        raise llm.LLMError("not enough chart data yet - run `python -m fengxiang collect` first")
    n = max(0, int(cfg["brief"].get("dig_queries") or 0))
    digged = ""
    if n:
        progress(f"brief: asking {llm.describe(cfg)} which leads to follow")
        reply = llm.chat(cfg, DIG_PROMPT[L].format(n=n), f"## Who the user is\n{persona}\n\n{leads}")
        try:
            queries = (llm.extract_json(reply).get("queries") or [])[:n]
        except (llm.LLMError, AttributeError):
            queries = []
        progress("brief: digging into " + ", ".join(str(x.get("q")) for x in queries if isinstance(x, dict)))
        digged = dig(con, [x for x in queries if isinstance(x, dict)], zh)
    when = fmt(None, "%m-%d %H:%M")
    progress("brief: writing")
    md = llm.chat(cfg, WRITE_PROMPT[L].format(when=when),
                  f"## Who the user is\n{persona}\n\n{leads}\n\n## Follow-up searches\n{digged or '(none)'}")
    md = md.strip()
    if md.startswith("```"):
        md = re.sub(r"^```\w*\n|\n```$", "", md)
    return save(con, cfg, md)


def save(con, cfg, md, model_note=None):
    d = cfg.brief_dir
    os.makedirs(d, exist_ok=True)
    name = "brief_" + fmt(None, "%Y%m%d_%H%M")
    md_path, html_path = os.path.join(d, name + ".md"), os.path.join(d, name + ".html")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md + "\n")
    title = next((ln.lstrip("# ").strip() for ln in md.splitlines() if ln.startswith("# ")), name)
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(md2html(md, lang(cfg)))
    with con:
        con.execute("INSERT INTO briefs (created_at, title, md_path, html_path, model, note) VALUES (?,?,?,?,?,?)",
                    (int(time.time()), title, md_path, html_path, model_note or llm.describe(cfg), None))
    return {"md": md_path, "html": html_path, "title": title}


def scheduled_tick(con, cfg):
    """Called every minute by the service: run once a day at brief.schedule (local time)."""
    sched = str(cfg["brief"].get("schedule") or "").strip()
    if not sched or not enabled(cfg):
        return
    hh, mm = (int(x) for x in sched.split(":"))
    today = fmt(None, "%Y-%m-%d")
    now_hm = fmt(None, "%H:%M")
    if now_hm < f"{hh:02d}:{mm:02d}" or store.get_meta(con, "brief_last_day") == today:
        return
    tries = int(store.get_meta(con, f"brief_tries_{today}", 0))
    last = int(store.get_meta(con, "brief_last_try", 0))
    if tries >= 3 or time.time() - last < 1800:
        return
    store.set_meta(con, f"brief_tries_{today}", tries + 1)
    store.set_meta(con, "brief_last_try", int(time.time()))
    try:
        r = generate(con, cfg)
        store.set_meta(con, "brief_last_day", today)
        log(f"brief written: {r['html']}")
    except Exception as e:  # noqa: BLE001
        store.set_meta(con, "brief_last_error", f"{fmt()} {type(e).__name__}: {e}"[:500])
        log(f"brief failed (attempt {tries + 1}/3): {type(e).__name__}: {e}")


# ---------- Markdown -> standalone HTML (headings, lists, links, bold) ----------

CSS = """
:root{color-scheme:light dark;--bg:#f6f4ef;--fg:#1d1c1a;--mut:#6b675f;--card:#fff;--line:#e3dfd6;--acc:#b4441f}
@media(prefers-color-scheme:dark){:root{--bg:#141414;--fg:#ece9e2;--mut:#a09b90;--card:#1e1e1e;--line:#33312d;--acc:#ff8a4c}}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.75 -apple-system,"PingFang SC","Microsoft YaHei","Noto Sans CJK SC",sans-serif}
main{max-width:860px;margin:0 auto;padding:36px 22px 80px}
h1{font-size:28px;margin:0 0 20px}
h2{font-size:20px;margin:34px 0 10px;padding-top:18px;border-top:1px solid var(--line)}
h2.op{background:var(--card);border:1px solid var(--line);border-left:5px solid var(--acc);border-radius:8px;padding:12px 16px}
ul{padding-left:22px;margin:8px 0}li{margin:6px 0}
a{color:var(--acc);text-decoration:none}a:hover{text-decoration:underline}
strong{font-weight:650}p{margin:10px 0}hr{border:0;border-top:1px solid var(--line);margin:24px 0}.foot{color:var(--mut);font-size:13px;margin-top:40px}
"""


def inline(s):
    s = html.escape(s, quote=False)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2" target="_blank" rel="noopener">\1</a>', s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    return s


def md2html(md, language="zh"):
    out, depth, title = [], 0, "Brief"

    def close(to=0):
        nonlocal depth
        while depth > to:
            out.append("</ul>")
            depth -= 1
    for line in md.splitlines():
        if not line.strip():
            continue
        if re.match(r"^\s*([-*_])\1{2,}\s*$", line):
            close()
            out.append("<hr>")
            continue
        m = re.match(r"^(#{1,4})\s+(.*)", line)
        li = re.match(r"^(\s*)[-*]\s+(.*)", line)
        if m:
            close()
            lv = min(len(m.group(1)), 3)
            if lv == 1:
                title = m.group(2)
            cls = ' class="op"' if lv == 2 and re.match(r"(机会|Opportunity)\s*\d", m.group(2)) else ""
            out.append(f"<h{lv}{cls}>{inline(m.group(2))}</h{lv}>")
        elif li:
            want = 1 + len(li.group(1)) // 2
            while depth < want:
                out.append("<ul>")
                depth += 1
            close(want)
            out.append(f"<li>{inline(li.group(2))}</li>")
        else:
            close()
            out.append(f"<p>{inline(line.strip())}</p>")
    close()
    foot = ("风向台 · 根据公开热榜和公开检索由 AI 写成，数字是采集当时的值，仅供参考。" if language == "zh" else
            "Fengxiang · written by an AI model from public charts and public searches; numbers are as captured. For reference only.")
    return (f'<!doctype html><html lang="{"zh-CN" if language == "zh" else "en"}"><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title>'
            f"<style>{CSS}</style><main>{''.join(out)}<p class=\"foot\">{foot}</p></main></html>")
