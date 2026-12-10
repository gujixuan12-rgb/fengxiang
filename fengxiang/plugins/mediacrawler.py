"""Login-based data (Douyin / Xiaohongshu / Bilibili search results, comments) via MediaCrawler.

Fengxiang does not log in anywhere itself. Instead you run the open-source crawler
MediaCrawler (https://github.com/NanmiCoder/MediaCrawler) with *your own* account — it can drive
your already logged-in Chrome through its CDP mode — and point `plugins.mediacrawler.data_dir`
at its output folder. Every N minutes the new/changed files are imported into the warehouse,
deduplicated, and shown on the dashboard and in the AI brief.

Supported layout (MediaCrawler's json or jsonl output):
    <data_dir>/<douyin|dy|bilibili|bili|xhs|xiaohongshu>/<json|jsonl>/*contents*.json(l)
    <data_dir>/<...>/<json|jsonl>/*comments*.json(l)
"""
import glob
import hashlib
import json
import os
import subprocess
import time

from .. import store
from ..util import log

PLATFORM_DIRS = {"douyin": "douyin", "dy": "douyin", "bilibili": "bilibili", "bili": "bilibili",
                 "xhs": "xiaohongshu", "xiaohongshu": "xiaohongshu"}


def file_sha(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def records(path):
    if path.endswith(".jsonl"):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    yield json.loads(line)
    else:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        for r in data if isinstance(data, list) else [data]:
            if isinstance(r, dict):
                yield r


def contents(con, platform, path):
    n = 0
    for r in records(path):
        seen = store.to_sec(r.get("last_modify_ts")) or int(os.path.getmtime(path))
        akey = str(r.get("sec_uid") or r.get("user_id") or r.get("creator_hash") or "") or None
        if akey:
            store.put_author(con, platform, akey, "real" if (r.get("sec_uid") or r.get("user_id")) else "hash",
                             nickname=r.get("nickname"), signature=r.get("user_signature"), seen=seen)
        if platform == "douyin":
            wid = str(r["aweme_id"])
            store.put_work(con, platform, wid, seen, akey, kind="video", title=r.get("title"), description=r.get("desc"),
                           url=r.get("aweme_url") or f"https://www.douyin.com/video/{wid}", cover_url=r.get("cover_url"),
                           published_at=store.to_sec(r.get("create_time")))
            store.put_work_snapshot(con, platform, wid, seen, likes=r.get("liked_count"), comments=r.get("comment_count"),
                                    shares=r.get("share_count"), collects=r.get("collected_count"))
            tags = store.tags_in(r.get("desc"))
        elif platform == "bilibili":
            wid = str(r["video_id"])
            store.put_work(con, platform, wid, seen, akey, kind=r.get("video_type") or "video", title=r.get("title"),
                           description=r.get("desc"), url=r.get("video_url"), cover_url=r.get("video_cover_url"),
                           published_at=store.to_sec(r.get("create_time")))
            store.put_work_snapshot(con, platform, wid, seen, likes=r.get("liked_count"), comments=r.get("video_comment"),
                                    shares=r.get("video_share_count"), collects=r.get("video_favorite_count"),
                                    plays=r.get("video_play_count"), coins=r.get("video_coin_count"),
                                    danmaku=r.get("video_danmaku"))
            tags = store.tags_in(r.get("desc"))
        else:
            wid = str(r["note_id"])
            store.put_work(con, platform, wid, seen, akey, kind=r.get("type"), title=r.get("title"), description=r.get("desc"),
                           url=r.get("note_url"), cover_url=(r.get("image_list") or "").split(",")[0] or None,
                           published_at=store.to_sec(r.get("time")))
            store.put_work_snapshot(con, platform, wid, seen, likes=r.get("liked_count"), comments=r.get("comment_count"),
                                    shares=r.get("share_count"), collects=r.get("collected_count"))
            tl = r.get("tag_list") or ""
            tags = [t for t in (tl.split(",") if isinstance(tl, str) else tl) if t]
        store.link_topics(con, platform, wid, tags, "tag")
        if r.get("source_keyword"):
            store.link_topics(con, platform, wid, [r["source_keyword"]], "keyword")
        n += 1
    return n


def comments(con, platform, path):
    wid_field = {"douyin": "aweme_id", "bilibili": "video_id", "xiaohongshu": "note_id"}[platform]
    n = 0
    for r in records(path):
        seen = store.to_sec(r.get("last_modify_ts")) or int(os.path.getmtime(path))
        store.put_comment(con, platform, str(r["comment_id"]), str(r[wid_field]), seen,
                          parent_id=r.get("parent_comment_id"), author_key=r.get("user_id") or r.get("creator_hash"),
                          nickname=r.get("nickname"), content=r.get("content"), likes=r.get("like_count"),
                          replies=r.get("sub_comment_count"), created_at=r.get("create_time"))
        n += 1
    return n


def classify(path):
    parts = os.path.normpath(path).split(os.sep)
    name = parts[-1]
    if len(parts) < 3 or parts[-2] not in ("json", "jsonl"):
        return None
    plat = PLATFORM_DIRS.get(parts[-3])
    if not plat:
        return None
    if "contents" in name:
        return lambda con: contents(con, plat, path)
    if "comments" in name:
        return lambda con: comments(con, plat, path)
    return None


def import_dir(con, root, quiet=False):
    """Import every recognised file under root. Unchanged files are skipped. Returns (files, rows, failed)."""
    files = sorted(glob.glob(os.path.join(root, "**", "*.json"), recursive=True) +
                   glob.glob(os.path.join(root, "**", "*.jsonl"), recursive=True))
    done = rows = failed = 0
    for path in files:
        fn = classify(path)
        if fn is None:
            continue
        sha = file_sha(path)
        old = con.execute("SELECT sha1 FROM ingest_files WHERE path = ?", (path,)).fetchone()
        if old and old["sha1"] == sha:
            continue
        try:
            with con:
                n = fn(con)
                con.execute("INSERT OR REPLACE INTO ingest_files VALUES (?,?,?,?)", (path, sha, n, int(time.time())))
            done += 1
            rows += n
            if not quiet:
                log(f"mediacrawler: imported {n:>5} rows  {os.path.relpath(path, root)}")
        except Exception as e:  # noqa: BLE001 - one bad file must not stop the rest
            failed += 1
            log(f"mediacrawler: failed {os.path.relpath(path, root)}: {type(e).__name__}: {e}")
    return done, rows, failed


def run_crawler(cfg, mc):
    cmd = (mc.get("run_command") or "").strip()
    if not cmd:
        return
    kws = cfg["watch"].get("keywords") or []
    jobs = [cmd.replace("{keyword}", f'"{k}"') for k in kws] if "{keyword}" in cmd else [cmd]
    for c in jobs:
        try:
            r = subprocess.run(c, shell=True, cwd=cfg.resolve(mc.get("run_cwd")) or None, capture_output=True,
                               text=True, timeout=int(mc.get("run_timeout") or 900))
            log(f"mediacrawler: command exited {r.returncode}: {c[:80]}")
        except subprocess.TimeoutExpired:
            log(f"mediacrawler: command timed out: {c[:80]}")


def tick(con, cfg, force=False):
    from .. import store as st
    mc = cfg["plugins"]["mediacrawler"]
    root = cfg.resolve(mc.get("data_dir"))
    if not root or not os.path.isdir(root):
        log(f"mediacrawler: data_dir not found: {root!r}")
        return
    every = float(mc.get("interval_minutes") or 30) * 60
    if not force and time.time() - int(st.get_meta(con, "mediacrawler_last", 0)) < every:
        return
    st.set_meta(con, "mediacrawler_last", int(time.time()))
    run_crawler(cfg, mc)
    import_dir(con, root)
