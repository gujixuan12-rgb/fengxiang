"""SQLite warehouse: one file, created on first use.

Two halves:
- charts:  boards / board_items  — every snapshot of every chart, kept as history;
- works:   works / work_snapshots / authors / music / topics / comments — individual videos/notes
           (from Bilibili charts, keyword searches and optional importers), deduplicated by
           (platform, id), with one engagement snapshot per capture time.
"""
import hashlib
import os
import re
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS boards (
  board_key TEXT PRIMARY KEY, platform TEXT NOT NULL, name TEXT NOT NULL,
  kind TEXT NOT NULL,                -- topic | video | music | trend (overseas platform) | media | feed
  region TEXT NOT NULL DEFAULT 'cn', -- cn | global
  interval_s INTEGER NOT NULL, last_try INTEGER, last_ok INTEGER, last_n INTEGER,
  last_err TEXT, fails INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS board_items (
  board_key TEXT NOT NULL, captured_at INTEGER NOT NULL, rank INTEGER NOT NULL,
  item_key TEXT NOT NULL, title TEXT, heat INTEGER, url TEXT, extra TEXT,
  PRIMARY KEY (board_key, captured_at, rank)
);
CREATE INDEX IF NOT EXISTS ix_board_items_key ON board_items (board_key, item_key, captured_at);
CREATE INDEX IF NOT EXISTS ix_board_items_t ON board_items (captured_at);
CREATE TABLE IF NOT EXISTS board_works (
  platform TEXT NOT NULL, work_id TEXT NOT NULL, first_board TEXT, first_seen INTEGER, last_on_board INTEGER,
  PRIMARY KEY (platform, work_id)
);
CREATE TABLE IF NOT EXISTS authors (
  platform TEXT NOT NULL, author_key TEXT NOT NULL, key_type TEXT NOT NULL,
  nickname TEXT, handle TEXT, signature TEXT, first_seen INTEGER,
  PRIMARY KEY (platform, author_key)
);
CREATE TABLE IF NOT EXISTS author_snapshots (
  platform TEXT NOT NULL, author_key TEXT NOT NULL, captured_at INTEGER NOT NULL,
  fans INTEGER, likes_total INTEGER, works_count INTEGER,
  PRIMARY KEY (platform, author_key, captured_at)
);
CREATE TABLE IF NOT EXISTS works (
  platform TEXT NOT NULL, work_id TEXT NOT NULL,
  author_key TEXT, kind TEXT, title TEXT, description TEXT,
  url TEXT, cover_url TEXT, media_url TEXT,
  duration_ms INTEGER, width INTEGER, height INTEGER,
  published_at INTEGER, music_id TEXT, first_seen INTEGER,
  PRIMARY KEY (platform, work_id)
);
CREATE TABLE IF NOT EXISTS work_snapshots (
  platform TEXT NOT NULL, work_id TEXT NOT NULL, captured_at INTEGER NOT NULL,
  likes INTEGER, comments INTEGER, shares INTEGER, collects INTEGER,
  plays INTEGER, coins INTEGER, danmaku INTEGER, recommends INTEGER,
  approx INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (platform, work_id, captured_at)
);
CREATE TABLE IF NOT EXISTS music (
  platform TEXT NOT NULL, music_id TEXT NOT NULL, id_type TEXT NOT NULL,
  title TEXT, author TEXT, is_original INTEGER, url TEXT, first_seen INTEGER,
  PRIMARY KEY (platform, music_id)
);
CREATE TABLE IF NOT EXISTS topics (topic_id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS work_topics (
  platform TEXT NOT NULL, work_id TEXT NOT NULL, topic_id INTEGER NOT NULL,
  source TEXT NOT NULL,              -- tag | zone | keyword | watch
  PRIMARY KEY (platform, work_id, topic_id, source)
);
CREATE TABLE IF NOT EXISTS comments (
  platform TEXT NOT NULL, comment_id TEXT NOT NULL, work_id TEXT NOT NULL, parent_id TEXT,
  author_key TEXT, nickname TEXT, content TEXT, likes INTEGER, replies INTEGER,
  created_at INTEGER, captured_at INTEGER,
  PRIMARY KEY (platform, comment_id)
);
CREATE TABLE IF NOT EXISTS ingest_files (path TEXT PRIMARY KEY, sha1 TEXT NOT NULL, rows INTEGER, imported_at INTEGER);
CREATE TABLE IF NOT EXISTS translations (src TEXT NOT NULL, lang TEXT NOT NULL, out TEXT NOT NULL, at INTEGER,
  PRIMARY KEY (src, lang));
CREATE TABLE IF NOT EXISTS briefs (brief_id INTEGER PRIMARY KEY, created_at INTEGER NOT NULL, title TEXT,
  md_path TEXT, html_path TEXT, model TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
CREATE INDEX IF NOT EXISTS ix_work_topics_topic ON work_topics (topic_id);
CREATE INDEX IF NOT EXISTS ix_works_author ON works (platform, author_key);
CREATE INDEX IF NOT EXISTS ix_comments_work ON comments (platform, work_id);
CREATE VIEW IF NOT EXISTS work_latest AS
SELECT s.* FROM work_snapshots s
JOIN (SELECT platform, work_id, MAX(captured_at) AS t FROM work_snapshots GROUP BY 1, 2) m
  ON m.platform = s.platform AND m.work_id = s.work_id AND m.t = s.captured_at;
"""


def connect(path, readonly=False):
    if readonly:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30, check_same_thread=False)
    else:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        con = sqlite3.connect(path, timeout=60, check_same_thread=False)
    con.row_factory = sqlite3.Row
    if not readonly:
        con.execute("PRAGMA journal_mode=WAL")   # readers (dashboard) are never blocked by the collector
        con.executescript(SCHEMA)
    return con


def get_meta(con, k, default=None):
    r = con.execute("SELECT v FROM meta WHERE k = ?", (k,)).fetchone()
    return r[0] if r else default


def set_meta(con, k, v):
    with con:
        con.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (k, str(v)))


# ---------- cleaning ----------

def parse_count(v):
    """'1.8万', '10万+', '1,399,331', 8481 -> (int, is_approximate)."""
    if v is None or v == "":
        return None, 0
    if isinstance(v, (int, float)):
        return int(v), 0
    s = str(v).strip().replace(",", "")
    approx = 1 if s.endswith("+") else 0
    s = s.rstrip("+")
    mult = 1
    if s.endswith("万") or s.lower().endswith("w"):
        mult, s, approx = 10_000, s[:-1], 1
    elif s.endswith("亿"):
        mult, s, approx = 100_000_000, s[:-1], 1
    try:
        return int(round(float(s) * mult)), approx
    except ValueError:
        return None, 0


def to_sec(ts):
    if ts in (None, ""):
        return None
    try:
        ts = int(float(ts))
    except (TypeError, ValueError):
        return None
    return ts // 1000 if ts > 10_000_000_000 else ts


_TAG_RE = re.compile(r"#([^\s#\[\]@]+)")


def tags_in(text):
    return [t.strip() for t in _TAG_RE.findall(text or "") if t.strip()]


def norm_topic(name):
    return re.sub(r"\s+", " ", str(name).strip().lstrip("#")).lower()


def sha1(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


# ---------- writes ----------

def put_author(con, platform, key, key_type, nickname=None, handle=None, signature=None, seen=None):
    con.execute(
        """INSERT INTO authors VALUES (?,?,?,?,?,?,?)
           ON CONFLICT (platform, author_key) DO UPDATE SET
             nickname = COALESCE(excluded.nickname, nickname),
             handle = COALESCE(excluded.handle, handle),
             signature = COALESCE(excluded.signature, signature),
             first_seen = MIN(first_seen, excluded.first_seen)""",
        (platform, key, key_type, nickname, handle, signature, seen or int(time.time())))


def put_author_snapshot(con, platform, key, captured_at, fans=None, likes_total=None, works_count=None):
    con.execute("INSERT OR IGNORE INTO author_snapshots VALUES (?,?,?,?,?,?)",
                (platform, key, captured_at, fans, likes_total, works_count))


WORK_COLS = ["kind", "title", "description", "url", "cover_url", "media_url",
             "duration_ms", "width", "height", "published_at", "music_id"]


def put_work(con, platform, work_id, seen, author_key=None, author_key_type="hash", **f):
    """Insert a new work, or fill empty fields of a known one. Returns True if it was new."""
    row = con.execute(
        "SELECT w.author_key, a.key_type FROM works w LEFT JOIN authors a "
        "ON a.platform = w.platform AND a.author_key = w.author_key "
        "WHERE w.platform = ? AND w.work_id = ?", (platform, work_id)).fetchone()
    if row is None:
        con.execute(
            f"INSERT INTO works (platform, work_id, author_key, {', '.join(WORK_COLS)}, first_seen) "
            f"VALUES (?,?,?,{','.join('?' * len(WORK_COLS))},?)",
            (platform, work_id, author_key, *[f.get(c) for c in WORK_COLS], seen))
        return True
    sets = ", ".join(f"{c} = COALESCE(?, {c})" for c in WORK_COLS)
    keep_old = row["author_key"] and (row["key_type"] == "real" and author_key_type != "real")
    new_author = row["author_key"] if (keep_old or not author_key) else author_key
    con.execute(f"UPDATE works SET {sets}, author_key = ?, first_seen = MIN(first_seen, ?) "
                "WHERE platform = ? AND work_id = ?",
                (*[f.get(c) for c in WORK_COLS], new_author, seen, platform, work_id))
    return False


def put_work_snapshot(con, platform, work_id, captured_at, **n):
    cols = ["likes", "comments", "shares", "collects", "plays", "coins", "danmaku", "recommends"]
    vals, approx = [], 0
    for c in cols:
        v, a = parse_count(n.get(c))
        vals.append(v)
        approx |= a
    cur = con.execute(
        f"INSERT OR IGNORE INTO work_snapshots (platform, work_id, captured_at, {', '.join(cols)}, approx) "
        f"VALUES (?,?,?,{','.join('?' * len(cols))},?)", (platform, work_id, captured_at, *vals, approx))
    return cur.rowcount == 1


def put_music(con, platform, music_id, id_type, seen, title=None, author=None, is_original=None, url=None):
    con.execute(
        """INSERT INTO music VALUES (?,?,?,?,?,?,?,?)
           ON CONFLICT (platform, music_id) DO UPDATE SET
             title = COALESCE(excluded.title, title), author = COALESCE(excluded.author, author),
             is_original = COALESCE(excluded.is_original, is_original), url = COALESCE(excluded.url, url)""",
        (platform, music_id, id_type, title, author, is_original, url, seen))


def link_topics(con, platform, work_id, names, source):
    for name in names:
        n = norm_topic(name)
        if not n:
            continue
        con.execute("INSERT OR IGNORE INTO topics (name) VALUES (?)", (n,))
        tid = con.execute("SELECT topic_id FROM topics WHERE name = ?", (n,)).fetchone()[0]
        con.execute("INSERT OR IGNORE INTO work_topics VALUES (?,?,?,?)", (platform, work_id, tid, source))


def put_comment(con, platform, comment_id, work_id, captured_at, **f):
    likes, _ = parse_count(f.get("likes"))
    replies, _ = parse_count(f.get("replies"))
    parent = f.get("parent_id")
    parent = None if parent in ("", "0", 0) else parent
    con.execute(
        """INSERT INTO comments VALUES (?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT (platform, comment_id) DO UPDATE SET
             likes = excluded.likes, replies = excluded.replies, captured_at = excluded.captured_at
           WHERE excluded.captured_at >= captured_at""",
        (platform, comment_id, work_id, parent, f.get("author_key"), f.get("nickname"),
         f.get("content"), likes, replies, to_sec(f.get("created_at")), captured_at))


def put_bili_video(con, v, now, board_key=None, topics_source="zone"):
    """A Bilibili video object from popular/ranking APIs -> works + snapshot. Returns a chart item dict."""
    wid = str(v["aid"])
    o, st = v.get("owner") or {}, v.get("stat") or {}
    akey = str(o.get("mid")) if o.get("mid") else None
    if akey:
        put_author(con, "bilibili", akey, "real", nickname=o.get("name"), seen=now)
    dim = v.get("dimension") or {}
    put_work(con, "bilibili", wid, now, akey, "real", kind="video", title=v.get("title"),
             description=v.get("desc"), url=f"https://www.bilibili.com/video/{v.get('bvid') or 'av' + wid}",
             cover_url=v.get("pic"), duration_ms=(v.get("duration") or 0) * 1000 or None,
             width=dim.get("width"), height=dim.get("height"), published_at=v.get("pubdate"))
    last = con.execute("SELECT MAX(captured_at) FROM work_snapshots WHERE platform = 'bilibili' AND work_id = ?",
                       (wid,)).fetchone()[0]
    if not last or now - last >= 1200:      # the same video is on several charts: one snapshot per 20 min is enough
        put_work_snapshot(con, "bilibili", wid, now, likes=st.get("like"), comments=st.get("reply"),
                          shares=st.get("share"), collects=st.get("favorite"), plays=st.get("view"),
                          coins=st.get("coin"), danmaku=st.get("danmaku"))
    zone = v.get("tnamev2") or v.get("tname")
    if zone:
        link_topics(con, "bilibili", wid, [zone], topics_source)
    if board_key:
        con.execute("INSERT INTO board_works VALUES (?,?,?,?,?) ON CONFLICT (platform, work_id) "
                    "DO UPDATE SET last_on_board = excluded.last_on_board", ("bilibili", wid, board_key, now, now))
    return bili_item(v)


def bili_item(v):
    wid = str(v["aid"])
    o, st = v.get("owner") or {}, v.get("stat") or {}
    zone = v.get("tnamev2") or v.get("tname")
    return dict(item_key=wid, title=v.get("title"), heat=st.get("view"),
                url=f"https://www.bilibili.com/video/{v.get('bvid') or 'av' + wid}",
                extra={"up": o.get("name"), "zone": zone, "likes": st.get("like")})
