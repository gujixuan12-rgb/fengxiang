"""Collection loop: fetch due charts, keep following Bilibili videos that left a chart, housekeeping."""
import json
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import net, sources, store
from .util import fmt, log


def sync_boards(con, cfg):
    """Register enabled sources in the boards table (name/interval updates are applied)."""
    with con:
        for s in sources.all_sources():
            con.execute(
                "INSERT INTO boards (board_key, platform, name, kind, region, interval_s) VALUES (?,?,?,?,?,?) "
                "ON CONFLICT (board_key) DO UPDATE SET name = excluded.name, kind = excluded.kind, "
                "region = excluded.region, interval_s = excluded.interval_s",
                (s.key, s.platform, s.name, s.kind, s.region, sources.interval(cfg, s)))


def download(s):
    """Network part only (safe to run in a worker thread). Returns (items, error)."""
    try:
        items = s.fetch(None, s.key, int(time.time()))
        if not items:
            raise RuntimeError("empty chart")
        return items, None
    except Exception as e:  # noqa: BLE001 - one broken source must not stop the others
        return None, f"{type(e).__name__}: {e}"[:300]


def save_board(con, s, items, err, now=None):
    """Write one fetched chart (or its error) to the database."""
    now = now or int(time.time())
    with con:
        if err:
            con.execute("UPDATE boards SET last_try = ?, last_err = ?, fails = fails + 1 WHERE board_key = ?",
                        (now, err, s.key))
            return
        for it in items:
            if it.get("_video"):
                store.put_bili_video(con, it["_video"], now, s.key)
        if unchanged(con, s.key, items):
            # identical to the previous snapshot (RSS feeds, weekly charts...): don't store a duplicate
            con.execute("UPDATE boards SET last_try = ?, last_ok = ?, last_n = ?, last_err = NULL, fails = 0 "
                        "WHERE board_key = ?", (now, now, len(items), s.key))
            return
        for it in items:
            extra = {k: v for k, v in (it.get("extra") or {}).items() if v not in (None, "", [])}
            con.execute("INSERT OR IGNORE INTO board_items VALUES (?,?,?,?,?,?,?,?)",
                        (s.key, now, it["rank"], str(it["item_key"])[:500], it.get("title"), it.get("heat"),
                         it.get("url"), json.dumps(extra, ensure_ascii=False) if extra else None))
        con.execute("UPDATE boards SET last_try = ?, last_ok = ?, last_n = ?, last_err = NULL, fails = 0 "
                    "WHERE board_key = ?", (now, now, len(items), s.key))


def unchanged(con, key, items):
    prev = con.execute("SELECT rank, item_key, heat FROM board_items WHERE board_key = ? AND captured_at = "
                       "(SELECT MAX(captured_at) FROM board_items WHERE board_key = ?) ORDER BY rank", (key, key)).fetchall()
    if len(prev) != len(items):
        return False
    return all((p[0], p[1], p[2]) == (it["rank"], str(it["item_key"])[:500], it.get("heat"))
               for p, it in zip(prev, sorted(items, key=lambda x: x["rank"])))


def fetch_board(con, s):
    items, err = download(s)
    save_board(con, s, items, err)
    return (0 if err else len(items)), err


def fetch_many(con, todo, workers=6, on_done=None):
    """Fetch sources concurrently, but one request at a time per platform (polite), writing results serially."""
    groups = {}
    for s in todo:
        groups.setdefault(s.platform, []).append(s)
    results = queue.Queue()

    def run_group(lst):
        for i, s in enumerate(lst):
            if i:
                time.sleep(1)
            results.put((s,) + download(s))
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(run_group, g) for g in groups.values()]
        for _ in range(len(todo)):
            s, items, err = results.get()
            save_board(con, s, items, err)
            if on_done:
                on_done(s, items, err)
        for f in futs:
            f.result()


def due(con, cfg, force=False, only=None):
    now = int(time.time())
    rows = {r["board_key"]: r for r in con.execute("SELECT * FROM boards")}
    out = []
    for s in sources.enabled(cfg):
        if only and s.key not in only:
            continue
        b = rows.get(s.key)
        if b is None:
            continue
        every = sources.interval(cfg, s)
        if b["fails"]:   # back off: interval, x2, x4 ... capped at 2 hours
            wait, base = min(7200, every * 2 ** min(b["fails"] - 1, 4)), b["last_try"]
        else:
            wait, base = every, b["last_ok"]
        if force or now - (base or 0) >= wait:
            out.append(s)
    return out


def follow_bili(con, limit=40):
    """Videos that were on a Bilibili chart: re-measure every 4h for 3 days, then daily until day 14."""
    now = int(time.time())
    rows = con.execute(
        """SELECT b.work_id, b.first_seen, s.captured_at FROM board_works b
           JOIN work_latest s ON s.platform = b.platform AND s.work_id = b.work_id
           JOIN works w ON w.platform = b.platform AND w.work_id = b.work_id
           WHERE b.platform = 'bilibili' AND b.first_seen > ? AND COALESCE(w.kind, 'video') != 'gone'""",
        (now - 14 * 86400,)).fetchall()
    todo = []
    for r in rows:
        every = 4 * 3600 if now - r["first_seen"] < 3 * 86400 else 86400
        over = (now - r["captured_at"]) / every
        if over >= 1:
            todo.append((over, r["work_id"]))
    todo.sort(reverse=True)
    done = 0
    for _, wid in todo[:limit]:
        t = int(time.time())
        try:
            r = net.get_json(f"https://api.bilibili.com/x/web-interface/view?aid={wid}", "https://www.bilibili.com/")
        except Exception:  # noqa: BLE001
            break
        with con:
            if r.get("code") == 0:
                st = r["data"]["stat"]
                store.put_work_snapshot(con, "bilibili", wid, t, likes=st.get("like"), comments=st.get("reply"),
                                        shares=st.get("share"), collects=st.get("favorite"), plays=st.get("view"),
                                        coins=st.get("coin"), danmaku=st.get("danmaku"))
                done += 1
            elif r.get("code") in (-404, 62002, 62012):   # deleted / hidden
                con.execute("UPDATE works SET kind = 'gone' WHERE platform = 'bilibili' AND work_id = ?", (wid,))
            else:
                break
        time.sleep(1.5)
    return done, len(todo)


def housekeeping(con, cfg):
    days = int(cfg.get("retention_days") or 0)
    if days <= 0:
        return 0
    cut = int(time.time()) - days * 86400
    with con:
        n = con.execute("DELETE FROM board_items WHERE captured_at < ?", (cut,)).rowcount
        con.execute("DELETE FROM translations WHERE at < ?", (cut,))
    return n


def tick(con, cfg, force=False, only=None, quiet=False):
    n = {"ok": 0, "fail": 0}

    def done(s, items, err):
        if err:
            n["fail"] += 1
            log(f"[{s.key}] failed: {err}")
        else:
            n["ok"] += 1
            if not quiet:
                log(f"[{s.key}] {s.name}: {len(items)} items")
    todo = due(con, cfg, force, only)
    if todo:
        fetch_many(con, todo, on_done=done)
    followed = 0
    if cfg["sources"].get("follow_bilibili") and not only:
        followed, _ = follow_bili(con)
    if n["ok"] or n["fail"] or followed:
        log(f"charts updated {n['ok']}, failed {n['fail']}; Bilibili follow-ups {followed}")
    return n["ok"], n["fail"]


class Loop:
    """What `run` does in the background: a chart thread, plus a second thread for the slow optional work
    (translation, watch searches, plugins, the daily AI brief) so a long model call never delays the charts."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.stop = threading.Event()

    def _steps(self, con, steps):
        for name, step in steps:
            if self.stop.is_set():
                return
            try:
                step()
            except Exception as e:  # noqa: BLE001
                log(f"{name} step error: {type(e).__name__}: {e}")

    def slow(self):
        from . import brief, plugins, translate, watch
        con = store.connect(self.cfg.db_path)
        self.stop.wait(20)
        while not self.stop.is_set():
            self._steps(con, (("translate", lambda: translate.tick(con, self.cfg)),
                              ("watch", lambda: watch.tick(con, self.cfg)),
                              ("plugins", lambda: plugins.tick(con, self.cfg)),
                              ("brief", lambda: brief.scheduled_tick(con, self.cfg))))
            self.stop.wait(60)

    def run(self):
        con = store.connect(self.cfg.db_path)
        sync_boards(con, self.cfg)
        threading.Thread(target=self.slow, name="slow-steps", daemon=True).start()
        last_house = 0
        while not self.stop.is_set():
            t0 = time.time()
            self._steps(con, (("charts", lambda: tick(con, self.cfg)),))
            store.set_meta(con, "heartbeat", int(time.time()))
            if time.time() - last_house > 6 * 3600:
                n = housekeeping(con, self.cfg)
                if n:
                    log(f"housekeeping: removed {n} chart rows older than {self.cfg['retention_days']} days")
                last_house = time.time()
            self.stop.wait(max(5, 60 - (time.time() - t0)))


def status_rows(con, cfg):
    en = {s.key for s in sources.enabled(cfg)}
    rows = []
    for b in con.execute("SELECT * FROM boards ORDER BY region, kind, rowid"):
        rows.append(dict(b, enabled=b["board_key"] in en,
                         last_ok_text=fmt(b["last_ok"], "%m-%d %H:%M") if b["last_ok"] else "never"))
    return rows
