"""Turning raw chart history into signals: cross-platform clusters, new entries, dark horses, music, keyword hits.

Everything here is plain SQL + string matching — no model needed. The AI brief reads the text this module produces.
"""
import json
import re
import time

from . import sources
from .util import fmt, w10k

STOP = set("the a an of to in on for and or with at by from is are be was were as it its this that after over "
           "new says say said vs how why what who will can could into about more than up out off not no".split())


def tokens(title):
    """Chinese: character bigrams. Latin scripts: lowercase words (stop words dropped)."""
    s = (title or "").lower()
    cjk = re.sub(r"[^一-鿿぀-ヿ가-힯]+", "", s)
    out = {cjk[i:i + 2] for i in range(len(cjk) - 1)}
    words = [w for w in re.findall(r"[a-z0-9][a-z0-9'\-]+", s) if w not in STOP and len(w) > 2]
    out |= {"w:" + w for w in words}
    if not out:
        flat = re.sub(r"[\W_]+", "", s)
        out = {flat} if flat else set()
    return out


def same_topic(a, b):
    inter = a & b
    if not inter:
        return False
    if all(x.startswith("w:") for x in inter):        # word overlap (overseas titles)
        return len(inter) >= 2 and len(inter) / min(len(a), len(b)) >= 0.5
    return len(inter) >= 3 and len(inter) / min(len(a), len(b)) >= 0.5


def latest(con, key, at=None):
    t = con.execute("SELECT MAX(captured_at) FROM board_items WHERE board_key = ? AND captured_at <= ?",
                    (key, at or 1 << 40)).fetchone()[0]
    if not t:
        return None, []
    return t, con.execute("SELECT * FROM board_items WHERE board_key = ? AND captured_at = ? ORDER BY rank",
                          (key, t)).fetchall()


def previous(con, key, t, gap=3300):
    """{item_key: rank} of the snapshot about an hour before t (None if no history yet)."""
    pt = con.execute("SELECT MAX(captured_at) FROM board_items WHERE board_key = ? AND captured_at <= ?",
                     (key, (t or 0) - gap)).fetchone()[0]
    if not pt:
        return None
    return {r[0]: r[1] for r in con.execute(
        "SELECT item_key, rank FROM board_items WHERE board_key = ? AND captured_at = ?", (key, pt))}


def first_seen(con, key, item):
    return con.execute("SELECT MIN(captured_at) FROM board_items WHERE board_key = ? AND item_key = ?",
                       (key, item)).fetchone()[0]


def board_keys(con, region, kinds):
    q = ",".join("?" * len(kinds))
    return [r[0] for r in con.execute(
        f"SELECT board_key FROM boards WHERE region = ? AND kind IN ({q}) AND last_ok IS NOT NULL ORDER BY rowid",
        (region, *kinds))]


def names(con):
    return {r[0]: r[1] for r in con.execute("SELECT board_key, name FROM boards")}


def cross_topics(con, keys, at=None, limit_per_board=50):
    """Group the latest items of several charts into topics ("the same thing on different platforms")."""
    clusters = []
    for key in keys:
        _, rows = latest(con, key, at)
        for r in rows[:limit_per_board]:
            g = tokens(r["title"])
            if not g:
                continue
            for c in clusters:
                if key not in c["boards"] and any(same_topic(g, x) for x in c["grams"]):
                    break
            else:
                c = {"boards": {}, "grams": []}
                clusters.append(c)
            c["boards"].setdefault(key, r)
            c["grams"].append(g)
    for c in clusters:
        c["title"] = min((r["title"] for r in c["boards"].values()), key=len)
        c["best"] = min(r["rank"] for r in c["boards"].values())
    clusters.sort(key=lambda c: (-len(c["boards"]), c["best"]))
    return clusters


def keyword_hits(con, keywords, hours=24):
    """Chart entries in the last N hours whose title contains a watched keyword."""
    if not keywords:
        return []
    now = int(time.time())
    out = []
    nm = names(con)
    for kw in keywords:
        rows = con.execute(
            """SELECT board_key, item_key, title, url, MIN(rank) best, MAX(captured_at) last, MIN(captured_at) first, MAX(heat) heat
               FROM board_items WHERE captured_at > ? AND title LIKE ? GROUP BY board_key, item_key
               ORDER BY last DESC, best LIMIT 30""", (now - hours * 3600, f"%{kw}%")).fetchall()
        for r in rows:
            out.append({"keyword": kw, "board": nm.get(r["board_key"], r["board_key"]), "board_key": r["board_key"],
                        "title": r["title"], "url": r["url"], "best": r["best"], "heat": r["heat"],
                        "first": r["first"], "last": r["last"]})
    return out


def music_cross(con, keys=("douyin_music", "netease_up", "netease_new", "qq_up", "qq_new", "kugou_up")):
    songs = {}
    nm = names(con)
    for key in keys:
        _, rows = latest(con, key)
        plat = key.split("_")[0]
        for r in rows[:60]:
            name = re.sub(r"\s+", "", (r["title"] or "").lower())
            sig = frozenset(p.split("(")[0].split("（")[0] for p in name.split("-") if p)
            s = songs.setdefault(sig, {"title": r["title"], "at": {}})
            s["at"].setdefault(plat, (nm.get(key, key), r["rank"]))
    multi = [s for s in songs.values() if len(s["at"]) >= 2]
    multi.sort(key=lambda s: (-len(s["at"]), min(v[1] for v in s["at"].values())))
    return multi


def bili_fresh(con, hours=72):
    """Bilibili chart videos published in the last 72h, with plays per hour."""
    now = int(time.time())
    rows = con.execute(
        """SELECT w.work_id, w.title, w.url, w.published_at, w.duration_ms, a.nickname, s.plays, s.likes, s.collects, s.shares,
                  (SELECT GROUP_CONCAT(t.name, '/') FROM work_topics wt JOIN topics t USING (topic_id)
                    WHERE wt.platform = w.platform AND wt.work_id = w.work_id AND wt.source = 'zone') zone
           FROM board_works b JOIN works w USING (platform, work_id) JOIN work_latest s USING (platform, work_id)
           LEFT JOIN authors a ON a.platform = w.platform AND a.author_key = w.author_key
           WHERE b.platform = 'bilibili' AND w.published_at > ?""", (now - hours * 3600,)).fetchall()
    out = []
    for r in rows:
        age = max(now - r["published_at"], 3600)
        out.append(dict(r, age_h=age / 3600, per_hour=int((r["plays"] or 0) / (age / 3600)),
                        like_rate=(r["likes"] or 0) / max(r["plays"] or 1, 1)))
    out.sort(key=lambda x: -x["per_hour"])
    return out


def leads(con, cfg, zh=True):
    """A plain-text "leads package": what the AI brief (or a human) starts from."""
    L = []
    w = L.append
    nm = names(con)
    now = int(time.time())
    start = con.execute("SELECT MIN(captured_at) FROM board_items").fetchone()[0]
    w(f"# Leads · {fmt(now)} (chart history since {fmt(start) if start else 'n/a'})")

    cn_topic = board_keys(con, "cn", ["topic"])
    if cn_topic:
        cs = cross_topics(con, cn_topic)
        w("\n## 1. China: topics on 2+ platforms at once (more platforms = nationwide)")
        for c in [c for c in cs if len(c["boards"]) >= 2][:35]:
            where = ", ".join(f"{nm.get(k, k)} #{r['rank']}" for k, r in c["boards"].items())
            w(f"- [{len(c['boards'])} platforms] {c['title']} | {where}")
        w("\n## 2. China: hot on only one platform (platform-specific, often better for content)")
        for key in cn_topic:
            solo = [r for c in cs if len(c["boards"]) == 1 for k, r in c["boards"].items() if k == key][:15]
            if solo:
                w(f"- {nm.get(key, key)}: " + "; ".join(
                    f"{r['rank']}.{r['title']}" + (f"({w10k(r['heat'], zh)})" if r["heat"] else "") for r in solo))

    fresh = bili_fresh(con)
    if fresh:
        w("\n## 3. Bilibili dark horses: on a chart less than 72h after publishing, by plays per hour")
        for r in fresh[:30]:
            w(f"- {r['title']} | {r['nickname']} | [{r['zone']}] | published {r['age_h']:.0f}h ago, plays {w10k(r['plays'], zh)}, "
              f"{w10k(r['per_hour'], zh)}/h, like rate {r['like_rate']:.1%}, favs {w10k(r['collects'], zh)}, "
              f"{(r['duration_ms'] or 0) // 1000}s | {r['url']}")
        zones = {}
        for r in fresh:
            z = zones.setdefault(r["zone"] or "?", [0, 0])
            z[0] += 1
            z[1] += r["plays"] or 0
        w("\n## 4. Bilibili zones with the most fresh chart videos (count / total plays)")
        for z, (n, p) in sorted(zones.items(), key=lambda kv: -kv[1][0])[:20]:
            w(f"- {z}: {n} videos, {w10k(p, zh)} plays")
    _, rk = latest(con, "bili_rank_rookie")
    if rk:
        w("\n## 5. Bilibili rookie chart (small creators that broke through)")
        for r in rk[:20]:
            ex = json.loads(r["extra"] or "{}")
            w(f"- {r['rank']}. {r['title']} | {ex.get('up')} | [{ex.get('zone')}] plays {w10k(r['heat'], zh)} | {r['url']}")

    multi = music_cross(con)
    if multi:
        w("\n## 6. Music: songs on rising/new charts of 2+ platforms")
        for s in multi[:20]:
            w(f"- {s['title']} | " + ", ".join(f"{b} #{rk_}" for b, rk_ in s["at"].values()))
    _, dm = latest(con, "douyin_music")
    if dm:
        w("\n## 6b. Douyin hot songs top 15 (what short videos actually use)")
        for r in dm[:15]:
            w(f"- {r['rank']}. {r['title']} heat {w10k(r['heat'], zh)}")

    g_keys = board_keys(con, "global", ["trend", "media"])
    if g_keys:
        cs = cross_topics(con, g_keys, limit_per_board=30)
        tr = translations(con, cfg)
        w("\n## 7. Overseas: stories on 2+ sources (trends + news media)")
        for c in [c for c in cs if len(c["boards"]) >= 2][:25]:
            where = ", ".join(f"{nm.get(k, k)} #{r['rank']}" for k, r in c["boards"].items())
            t = c["title"]
            w(f"- [{len(c['boards'])}] {t}" + (f" ({tr[t]})" if tr.get(t) else "") + f" | {where}")
        w("\n## 8. Overseas trends top 10 per source")
        for key in board_keys(con, "global", ["trend"]):
            _, rows = latest(con, key)
            w(f"- {nm.get(key, key)}: " + "; ".join(
                f"{r['rank']}.{r['title']}" + (f"({tr[r['title']]})" if tr.get(r['title']) else "") for r in rows[:10]))

    kws = cfg["watch"]["keywords"]
    if kws:
        hits = keyword_hits(con, kws)
        w("\n## 9. Watched keywords: chart hits in the last 24h")
        for h in hits[:30]:
            w(f"- [{h['keyword']}] {h['board']} best #{h['best']}: {h['title']}")
        if not hits:
            w("- (no chart hits)")
        rows = con.execute(
            """SELECT t.name kw, w.title, w.url, w.published_at, s.plays, s.likes, a.nickname FROM topics t
               JOIN work_topics wt USING (topic_id) JOIN works w USING (platform, work_id)
               JOIN work_latest s USING (platform, work_id)
               LEFT JOIN authors a ON a.platform = w.platform AND a.author_key = w.author_key
               WHERE wt.source = 'watch' AND w.published_at > ? ORDER BY s.plays DESC LIMIT 25""",
            (now - 14 * 86400,)).fetchall()
        if rows:
            w("\n## 10. Watched keywords: most played Bilibili videos published in the last 14 days")
            for r in rows:
                w(f"- [{r['kw']}] {r['title']} | {r['nickname']} | plays {w10k(r['plays'], zh)} likes {w10k(r['likes'], zh)} "
                  f"| {fmt(r['published_at'], '%m-%d')} | {r['url']}")

    rows = con.execute(
        """SELECT w.platform, w.title, w.description, w.url, s.likes, s.captured_at,
                  (SELECT p.likes FROM work_snapshots p WHERE p.platform = w.platform AND p.work_id = w.work_id
                     AND p.captured_at <= s.captured_at - 3600 ORDER BY p.captured_at DESC LIMIT 1) prev,
                  (SELECT p.captured_at FROM work_snapshots p WHERE p.platform = w.platform AND p.work_id = w.work_id
                     AND p.captured_at <= s.captured_at - 3600 ORDER BY p.captured_at DESC LIMIT 1) prev_t
           FROM works w JOIN work_latest s USING (platform, work_id)
           WHERE w.platform != 'bilibili' AND s.captured_at > ?""", (now - 86400,)).fetchall()
    mv = [(r, (r["likes"] - r["prev"]) / max((r["captured_at"] - r["prev_t"]) / 3600, 1)) for r in rows
          if r["prev"] is not None and r["likes"] is not None and r["likes"] > r["prev"]]
    if mv:
        w("\n## 11. Imported works (login-crawler plugin): fastest like growth in the last 24h")
        for r, v in sorted(mv, key=lambda x: -x[1])[:20]:
            w(f"- {r['platform']} {(r['title'] or r['description'] or '')[:50]} | likes {w10k(r['likes'], zh)} +{v:.0f}/h | {r['url']}")
    return "\n".join(L)


def translations(con, cfg):
    lang = cfg["translate"].get("target") or "zh"
    return {r[0]: r[1] for r in con.execute("SELECT src, out FROM translations WHERE lang = ?", (lang,))}


def source_meta():
    return {s.key: s for s in sources.all_sources()}
