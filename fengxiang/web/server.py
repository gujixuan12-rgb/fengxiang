"""Local dashboard: a tiny read-only HTTP server (standard library) + one static page.

    GET /                          the dashboard
    GET /api/overview?region=cn    KPIs, cross-platform topic matrix, ticker of new entries
    GET /api/boards?region=cn&kind=topic   latest snapshot of each chart with rank changes
    GET /api/history?board=K&item=I        24h rank history of one item
    GET /api/music                 songs rising on several music charts
    GET /api/watch                 watched keywords: chart hits + Bilibili search results
    GET /api/briefs                AI briefs list;  GET /briefs/<id>  one brief (HTML)
    GET /api/status                sources health, model/plugin status
"""
import json
import os
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .. import __version__, analysis, brief, llm, sources, store, translate
from ..util import log

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


class App:
    def __init__(self, cfg):
        self.cfg = cfg
        self.cache, self.lock = {}, threading.Lock()
        store.connect(cfg.db_path).close()          # make sure the schema exists

    def con(self):
        return store.connect(self.cfg.db_path, readonly=True)

    def cached(self, name, ttl, fn):
        with self.lock:
            hit = self.cache.get(name)
            if hit and time.time() - hit[0] < ttl:
                return hit[1]
        body = json.dumps(fn(), ensure_ascii=False).encode("utf-8")
        with self.lock:
            self.cache[name] = (time.time(), body)
        return body

    # ---------- data ----------

    def overview(self, region):
        con = self.con()
        try:
            now = int(time.time())
            kinds = ["topic"] if region == "cn" else ["trend", "media"]
            keys = analysis.board_keys(con, region, kinds)
            nm = analysis.names(con)
            tr = analysis.translations(con, self.cfg) if region == "global" else {}
            prev, ticker = {}, []
            for key in keys:
                t, rows = analysis.latest(con, key)
                prev[key] = analysis.previous(con, key, t)
                for r in con.execute(
                        """SELECT item_key, title, url, MIN(captured_at) t0 FROM board_items WHERE board_key = ?
                           GROUP BY item_key HAVING t0 > ? AND t0 > (SELECT MIN(captured_at) + 900 FROM board_items
                           WHERE board_key = ?) ORDER BY t0 DESC LIMIT 8""", (key, now - 3600, key)):
                    cur = next((x["rank"] for x in rows if x["item_key"] == r["item_key"]), None)
                    if cur:
                        ticker.append({"board": nm.get(key, key), "title": r["title"], "tr": tr.get(r["title"]),
                                       "url": r["url"], "t": r["t0"], "rank": cur})
            ticker.sort(key=lambda x: (-x["t"], x["rank"]))
            cs = analysis.cross_topics(con, keys, limit_per_board=50 if region == "cn" else 30)
            clusters = []
            for c in cs[:30]:
                bk, br = min(c["boards"].items(), key=lambda kv: kv[1]["rank"])
                spark = [[r[0], r[1]] for r in con.execute(
                    "SELECT captured_at, rank FROM board_items WHERE board_key = ? AND item_key = ? AND captured_at > ? ORDER BY 1",
                    (bk, br["item_key"], now - 8 * 3600))]
                fs = min(analysis.first_seen(con, k, r["item_key"]) or now for k, r in c["boards"].items())
                was = [prev[k].get(r["item_key"]) for k, r in c["boards"].items() if prev.get(k) is not None]
                was = [x for x in was if x]
                clusters.append({
                    "title": c["title"], "tr": tr.get(c["title"]), "n": len(c["boards"]), "best": br["rank"],
                    "best_board": nm.get(bk, bk), "first_seen": fs, "new": now - fs < 3600 and len(spark) > 1,
                    "delta": (min(was) - br["rank"]) if was else None, "spark": spark,
                    "cells": {k: {"rank": r["rank"], "title": r["title"], "url": r["url"], "item": r["item_key"]}
                              for k, r in c["boards"].items()}})
            start = con.execute("SELECT MIN(captured_at) FROM board_items").fetchone()[0] or now
            kpi = {
                "boards": len(keys),
                "on_boards": sum(len(analysis.latest(con, k)[1]) for k in keys),
                "multi": sum(1 for c in cs if len(c["boards"]) >= 3),
                "new_hour": con.execute(
                    f"""SELECT COUNT(*) FROM (SELECT MIN(captured_at) t0 FROM board_items i JOIN boards b USING (board_key)
                       WHERE b.region = ? AND b.kind IN ({','.join('?' * len(kinds))}) GROUP BY board_key, item_key
                       HAVING t0 > ? AND t0 > ?)""", (region, *kinds, now - 3600, start + 900)).fetchone()[0],
                "works": con.execute("SELECT COUNT(*) FROM works").fetchone()[0],
                "history_from": start,
            }
            return {"now": now, "region": region, "columns": [{"key": k, "name": nm.get(k, k)} for k in keys],
                    "clusters": clusters, "ticker": ticker[:30], "kpi": kpi,
                    "heartbeat": int(store.get_meta(con, "heartbeat", 0) or 0)}
        finally:
            con.close()

    def boards(self, region, kind):
        con = self.con()
        try:
            kinds = [kind] if kind else (["topic"] if region == "cn" else ["trend", "media"])
            tr = analysis.translations(con, self.cfg) if region == "global" else {}
            out = []
            for b in con.execute(
                    f"SELECT * FROM boards WHERE region = ? AND kind IN ({','.join('?' * len(kinds))}) "
                    "AND last_ok IS NOT NULL ORDER BY rowid", (region, *kinds)):
                t, rows = analysis.latest(con, b["board_key"])
                pv = analysis.previous(con, b["board_key"], t)
                items = []
                for r in rows[:50]:
                    was = pv.get(r["item_key"]) if pv is not None else None
                    items.append({"rank": r["rank"], "title": r["title"], "tr": tr.get(r["title"]), "heat": r["heat"],
                                  "url": r["url"], "item": r["item_key"], "extra": json.loads(r["extra"] or "{}"),
                                  "delta": (was - r["rank"]) if was else None, "new": pv is not None and was is None})
                if b["kind"] == "video":       # covers live in the works table, not in every snapshot
                    ids = [it["item"] for it in items]
                    cov = dict(con.execute(f"SELECT work_id, cover_url FROM works WHERE platform = 'bilibili' AND "
                                           f"work_id IN ({','.join('?' * len(ids))})", ids).fetchall()) if ids else {}
                    for it in items:
                        it["extra"]["cover"] = cov.get(it["item"])
                out.append({"key": b["board_key"], "name": b["name"], "platform": b["platform"], "kind": b["kind"],
                            "captured_at": t, "fails": b["fails"], "items": items})
            return {"now": int(time.time()), "boards": out}
        finally:
            con.close()

    def history(self, board, item):
        con = self.con()
        try:
            pts = con.execute("SELECT captured_at, rank, heat FROM board_items WHERE board_key = ? AND item_key = ? "
                              "AND captured_at > ? ORDER BY 1", (board, item, int(time.time()) - 86400)).fetchall()
            return {"board": board, "item": item, "pts": [list(p) for p in pts]}
        finally:
            con.close()

    def music(self):
        con = self.con()
        try:
            return {"cross": [{"title": s["title"], "at": [{"board": b, "rank": r} for b, r in s["at"].values()]}
                              for s in analysis.music_cross(con)[:40]]}
        finally:
            con.close()

    def watch(self):
        con = self.con()
        try:
            kws = self.cfg["watch"]["keywords"]
            vids = con.execute(
                """SELECT t.name kw, w.work_id, w.title, w.url, w.published_at, s.plays, s.likes, s.collects, a.nickname
                   FROM topics t JOIN work_topics wt USING (topic_id) JOIN works w USING (platform, work_id)
                   JOIN work_latest s USING (platform, work_id)
                   LEFT JOIN authors a ON a.platform = w.platform AND a.author_key = w.author_key
                   WHERE wt.source = 'watch' ORDER BY w.published_at DESC LIMIT 120""").fetchall()
            return {"keywords": kws, "hits": analysis.keyword_hits(con, kws, 48),
                    "videos": [dict(v) for v in vids]}
        finally:
            con.close()

    def briefs(self):
        con = self.con()
        try:
            rows = [dict(r) for r in con.execute(
                "SELECT brief_id, created_at, title, model FROM briefs ORDER BY created_at DESC LIMIT 60")]
            return {"enabled": brief.enabled(self.cfg), "llm": llm.available(self.cfg), "briefs": rows,
                    "schedule": self.cfg["brief"].get("schedule"),
                    "last_error": store.get_meta(con, "brief_last_error")}
        finally:
            con.close()

    def brief_html(self, bid):
        con = self.con()
        try:
            r = con.execute("SELECT html_path FROM briefs WHERE brief_id = ?", (bid,)).fetchone()
        finally:
            con.close()
        if not r or not os.path.isfile(r[0]):
            return None
        with open(r[0], "rb") as f:
            return f.read()

    def status(self):
        con = self.con()
        try:
            en = {s.key for s in sources.enabled(self.cfg)}
            meta = analysis.source_meta()
            rows = []
            for b in con.execute("SELECT * FROM boards ORDER BY region, kind, rowid"):
                s = meta.get(b["board_key"])
                rows.append({"key": b["board_key"], "name": b["name"], "name_en": s.name_en if s else b["name"],
                             "kind": b["kind"], "region": b["region"], "enabled": b["board_key"] in en,
                             "interval": b["interval_s"], "last_ok": b["last_ok"], "last_n": b["last_n"],
                             "fails": b["fails"], "last_err": b["last_err"]})
            p = self.cfg["plugins"]["mediacrawler"]
            return {"version": __version__, "now": int(time.time()), "demo": bool(store.get_meta(con, "demo")),
                    "heartbeat": int(store.get_meta(con, "heartbeat", 0) or 0), "sources": rows,
                    "llm": {"available": llm.available(self.cfg),
                            "describe": llm.describe(self.cfg) if llm.available(self.cfg) else None},
                    "brief": brief.enabled(self.cfg), "translate": translate.enabled(self.cfg),
                    "watch": self.cfg["watch"]["keywords"],
                    "plugins": {"mediacrawler": bool(p.get("enabled"))},
                    "works": {r[0]: r[1] for r in con.execute("SELECT platform, COUNT(*) FROM works GROUP BY 1")}}
        finally:
            con.close()


def make_handler(app):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, ctype):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def json(self, body):
            self.send(200, body, "application/json; charset=utf-8")

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            qs = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
            region = "global" if qs.get("region") == "global" else "cn"
            try:
                if u.path in ("/", "/index.html"):
                    with open(os.path.join(STATIC, "index.html"), "rb") as f:
                        self.send(200, f.read(), "text/html; charset=utf-8")
                elif u.path == "/api/overview":
                    self.json(app.cached("ov_" + region, 15, lambda: app.overview(region)))
                elif u.path == "/api/boards":
                    kind = qs.get("kind") if qs.get("kind") in ("topic", "video", "music", "trend", "media") else None
                    self.json(app.cached(f"b_{region}_{kind}", 15, lambda: app.boards(region, kind)))
                elif u.path == "/api/history":
                    self.json(json.dumps(app.history(qs.get("board", ""), qs.get("item", "")),
                                         ensure_ascii=False).encode("utf-8"))
                elif u.path == "/api/music":
                    self.json(app.cached("music", 60, app.music))
                elif u.path == "/api/watch":
                    self.json(app.cached("watch", 30, app.watch))
                elif u.path == "/api/briefs":
                    self.json(app.cached("briefs", 10, app.briefs))
                elif u.path.startswith("/briefs/"):
                    tail = u.path.rsplit("/", 1)[-1]
                    body = app.brief_html(int(tail)) if tail.isdigit() else None
                    if body is None:
                        self.send(404, b"not found", "text/plain")
                    else:
                        self.send(200, body, "text/html; charset=utf-8")
                elif u.path == "/api/status":
                    self.json(app.cached("status", 10, app.status))
                else:
                    self.send(404, b"not found", "text/plain")
            except BrokenPipeError:
                pass
            except Exception as e:  # noqa: BLE001
                log(f"web error {u.path}: {type(e).__name__}: {e}")
                try:
                    self.send(500, json.dumps({"error": f"{type(e).__name__}: {e}"}).encode(), "application/json")
                except Exception:  # noqa: BLE001
                    pass
    return H


def serve(cfg, stop_event=None):
    host, port = cfg["web"]["host"], int(cfg["web"]["port"])
    httpd = ThreadingHTTPServer((host, port), make_handler(App(cfg)))
    httpd.daemon_threads = True
    shown = "127.0.0.1" if host in ("0.0.0.0", "") else host
    log(f"dashboard: http://{shown}:{port}/")
    if stop_event is not None:
        threading.Thread(target=lambda: (stop_event.wait(), httpd.shutdown()), daemon=True).start()
    httpd.serve_forever()
