"""Chinese platforms: trending-search charts, Bilibili video charts, music charts.

All endpoints are the public ones the platforms' own web/mobile pages call without login.
They can change without notice; a failing source is retried with back-off and shown on the status page.
"""
import json
import re
import time
import urllib.parse

from .. import net, store
from ..util import num
from . import Source

q = urllib.parse.quote


# ---------- trending searches ----------

def _douyin(con, key, now):
    u = ("https://www.douyin.com/aweme/v1/web/hot/search/list/?device_platform=webapp&aid=6383"
         "&channel=channel_pc_web&detail_list=1")
    d = net.get_json(u, "https://www.douyin.com/")["data"]
    out = []
    for i, w in enumerate(d.get("word_list") or [], 1):
        sid = w.get("sentence_id")
        out.append(dict(rank=i, item_key=w["word"], title=w["word"], heat=num(w.get("hot_value")),
                        url=f"https://www.douyin.com/hot/{sid}" if sid else
                        "https://www.douyin.com/search/" + q(w["word"]),
                        extra={"videos": w.get("video_count"), "label": w.get("label") or None}))
    return out


def _weibo(con, key, now):
    out = []
    for w in net.get_json("https://weibo.com/ajax/side/hotSearch", "https://weibo.com/")["data"].get("realtime") or []:
        if w.get("is_ad"):
            continue
        word = w.get("word") or w.get("note")
        out.append(dict(rank=len(out) + 1, item_key=word, title=w.get("note") or word, heat=num(w.get("num")),
                        url="https://s.weibo.com/weibo?q=" + q("#" + word + "#"),
                        extra={"label": w.get("label_name") or None}))
    return out


def _bili_hot(con, key, now):
    d = net.bili("/x/web-interface/wbi/search/square?limit=50")
    return [dict(rank=i, item_key=w["keyword"], title=w.get("show_name") or w["keyword"], heat=num(w.get("heat_score")),
                 url="https://search.bilibili.com/all?keyword=" + q(w["keyword"]))
            for i, w in enumerate(d["trending"]["list"], 1)]


def _baidu(con, key, now):
    c = net.get_json("https://top.baidu.com/api/board?platform=wise&tab=realtime")["data"]["cards"][0]["content"]
    if c and isinstance(c[0], dict) and "content" in c[0]:
        c = c[0]["content"]
    out = []
    for w in c:
        if w.get("isTop"):
            continue
        out.append(dict(rank=len(out) + 1, item_key=w["word"], title=w["word"], heat=num(w.get("hotScore")),
                        url=w.get("url") or "https://www.baidu.com/s?wd=" + q(w["word"]),
                        extra={"label": w.get("newHotName") or None}))
    return out


def _toutiao(con, key, now):
    d = net.get_json("https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc")["data"]
    return [dict(rank=i, item_key=w["Title"], title=w["Title"], heat=num(w.get("HotValue")),
                 url=f"https://www.toutiao.com/trending/{w.get('ClusterIdStr')}/",
                 extra={"label": w.get("Label") or None, "category": w.get("InterestCategory")})
            for i, w in enumerate(d, 1)]


def _zhihu(con, key, now):
    out = []
    for i, w in enumerate(net.get_json("https://api.zhihu.com/topstory/hot-list?limit=50")["data"], 1):
        t = w.get("target") or {}
        m = re.search(r"([\d.]+)\s*万", w.get("detail_text") or "")
        out.append(dict(rank=i, item_key=str(t.get("id")), title=t.get("title"),
                        heat=int(float(m.group(1)) * 10000) if m else None,
                        url=f"https://www.zhihu.com/question/{t.get('id')}"))
    return out


def _kuaishou(con, key, now):
    h = net.get_text("https://www.kuaishou.com/?isHome=1")
    m = re.search(r"window\.__APOLLO_STATE__=(\{.*?\});", h)
    if not m:
        raise RuntimeError("hot list not found in page (layout changed?)")
    a = json.loads(m.group(1))["defaultClient"]
    out = []
    for k, w in a.items():
        if not k.startswith("VisionHotRankItem"):
            continue
        out.append(dict(rank=len(out) + 1, item_key=w["name"], title=w["name"], heat=num(w.get("hotValue")),
                        url="https://www.kuaishou.com/search/video?searchKey=" + q(w["name"]),
                        extra={"label": w.get("tagType") or None}))
    return out


def _qqnews(con, key, now):
    out = []
    for w in net.get_json("https://r.inews.qq.com/gw/event/hot_ranking_list?page_size=50")["idlist"][0]["newslist"]:
        ev = w.get("hotEvent")
        if not ev:
            continue
        out.append(dict(rank=len(out) + 1, item_key=ev.get("title") or w["title"], title=w["title"],
                        heat=num(ev.get("hotScore")), url=w.get("url")))
    return out


# ---------- Bilibili video charts (videos also go into the works table) ----------

def _bili_item(v, rank):
    """Chart item for a Bilibili video; the raw object rides along in _video and is written to the works table."""
    return dict(store.bili_item(v), rank=rank, _video=v)


def _bili_popular(con, key, now):
    out = []
    for pn in range(1, 5):
        for v in net.bili(f"/x/web-interface/popular?ps=50&pn={pn}")["list"]:
            out.append(_bili_item(v, len(out) + 1))
        time.sleep(1)
    return out


def _bili_rank(rid, typ="all"):
    def f(con, key, now):
        d = net.bili(f"/x/web-interface/ranking/v2?rid={rid}&type={typ}")
        return [_bili_item(v, i) for i, v in enumerate(d["list"], 1)]
    return f


# ---------- music ----------

def _netease(pid):
    def f(con, key, now):
        d = net.get_json(f"https://music.163.com/api/v6/playlist/detail?id={pid}&n=100", "https://music.163.com/")["playlist"]
        return [dict(rank=i, item_key=str(t["id"]), url=f"https://music.163.com/#/song?id={t['id']}",
                     title=t["name"] + " - " + "/".join(a["name"] for a in t.get("ar") or []), heat=num(t.get("pop")))
                for i, t in enumerate(d["tracks"], 1)]
    return f


def _qqmusic(topid):
    def f(con, key, now):
        d = net.get_json(f"https://c.y.qq.com/v8/fcg-bin/fcg_v8_toplist_cp.fcg?topid={topid}&format=json&platform=yqq.json",
                         "https://y.qq.com/")
        out = []
        for i, s in enumerate(d["songlist"][:100], 1):
            x = s["data"]
            out.append(dict(rank=i, item_key=x["songmid"], url=f"https://y.qq.com/n/ryqq/songDetail/{x['songmid']}",
                            title=x["songname"] + " - " + "/".join(a["name"] for a in x.get("singer") or []),
                            heat=num(s.get("in_count"))))
        return out
    return f


def _kugou(rankid):
    def f(con, key, now):
        d = net.get_json(f"http://mobilecdnbj.kugou.com/api/v3/rank/song?rankid={rankid}&page=1&pagesize=100")["data"]["info"]
        return [dict(rank=i, item_key=str(s.get("album_audio_id") or s["hash"]), title=s["filename"])
                for i, s in enumerate(d, 1)]
    return f


def _douyin_music(con, key, now):
    """Douyin hot-song chart (updated weekly by Douyin, ~50-60 songs): the background music short videos actually use."""
    base = "https://aweme.snssdk.com/aweme/v1/chart/music/list/?chart_id=6853972723954146568&count=50"
    out, cur = [], 0
    for _ in range(4):
        r = net.get_json(base + f"&cursor={cur}")
        ml = r.get("music_list") or []
        for m in ml:
            mi = m["music_info"]
            out.append(dict(rank=len(out) + 1, item_key=mi["id_str"], heat=num(m.get("heat")),
                            title=(mi.get("title") or "") + " - " + (mi.get("author") or ""),
                            url=f"https://www.douyin.com/music/{mi['id_str']}"))
        if not r.get("has_more") or not ml:
            break
        cur = r.get("cursor")
    return out


BILI_ZONES = [(1, "动画", "Animation"), (3, "音乐", "Music"), (4, "游戏", "Gaming"), (5, "娱乐", "Entertainment"),
              (36, "知识", "Knowledge"), (188, "科技", "Tech"), (119, "鬼畜", "Remix"), (129, "舞蹈", "Dance"),
              (155, "时尚", "Fashion"), (160, "生活", "Life"), (181, "影视", "Film & TV"), (211, "美食", "Food"),
              (217, "动物", "Animals"), (223, "汽车", "Cars"), (234, "运动", "Sports")]


def _s(key, platform, name, name_en, kind, group, every, fn, default_on=True):
    return Source(key, platform, name, name_en, kind, "cn", group, every, fn, default_on=default_on)


SOURCES = [
    _s("douyin_hot", "douyin", "抖音热榜", "Douyin trending", "topic", "cn_topic", 600, _douyin),
    _s("weibo_hot", "weibo", "微博热搜", "Weibo trending", "topic", "cn_topic", 600, _weibo),
    _s("bili_hot", "bilibili", "B站热搜", "Bilibili trending", "topic", "cn_topic", 600, _bili_hot),
    _s("kuaishou_hot", "kuaishou", "快手热榜", "Kuaishou trending", "topic", "cn_topic", 600, _kuaishou),
    _s("baidu_hot", "baidu", "百度热搜", "Baidu trending", "topic", "cn_topic", 600, _baidu),
    _s("toutiao_hot", "toutiao", "头条热榜", "Toutiao trending", "topic", "cn_topic", 600, _toutiao),
    _s("zhihu_hot", "zhihu", "知乎热榜", "Zhihu hot list", "topic", "cn_topic", 600, _zhihu),
    _s("qqnews_hot", "qqnews", "腾讯新闻热榜", "Tencent News hot", "topic", "cn_topic", 600, _qqnews),
    _s("bili_popular", "bilibili", "B站综合热门", "Bilibili popular", "video", "cn_video", 1800, _bili_popular),
    _s("bili_rank_all", "bilibili", "B站全站排行", "Bilibili top 100", "video", "cn_video", 3600, _bili_rank(0)),
    _s("bili_rank_origin", "bilibili", "B站原创排行", "Bilibili originals", "video", "cn_video", 3600, _bili_rank(0, "origin")),
    _s("bili_rank_rookie", "bilibili", "B站新人排行", "Bilibili rookies", "video", "cn_video", 3600, _bili_rank(0, "rookie")),
] + [
    _s(f"bili_rank_{rid}", "bilibili", f"B站{name}区排行", f"Bilibili {en}", "video", "cn_video", 3600, _bili_rank(rid))
    for rid, name, en in BILI_ZONES
] + [
    _s("douyin_music", "douyin", "抖音热歌榜", "Douyin hot songs", "music", "cn_music", 3600, _douyin_music),
    # NetEase is off by default: from overseas/proxied networks it often streams so slowly that it times out.
    # On a direct mainland-China connection it usually works — add the keys to sources.enable to try it.
    _s("netease_up", "netease", "网易云飙升榜", "NetEase rising", "music", "cn_music", 3600, _netease(19723756), False),
    _s("netease_new", "netease", "网易云新歌榜", "NetEase new", "music", "cn_music", 3600, _netease(3779629), False),
    _s("netease_hot", "netease", "网易云热歌榜", "NetEase hot", "music", "cn_music", 3600, _netease(3778678), False),
    _s("qq_up", "qqmusic", "QQ音乐飙升榜", "QQ Music rising", "music", "cn_music", 3600, _qqmusic(62)),
    _s("qq_hot", "qqmusic", "QQ音乐热歌榜", "QQ Music hot", "music", "cn_music", 3600, _qqmusic(26)),
    _s("qq_new", "qqmusic", "QQ音乐新歌榜", "QQ Music new", "music", "cn_music", 3600, _qqmusic(27)),
    _s("kugou_up", "kugou", "酷狗飙升榜", "Kugou rising", "music", "cn_music", 3600, _kugou(6666)),
    _s("kugou_top", "kugou", "酷狗TOP500", "Kugou top 500", "music", "cn_music", 3600, _kugou(8888)),
]


# ---------- search suggestions (used by `sug` and the AI brief's follow-up searches) ----------

def suggestions(word):
    """What people actually type after this word, per platform. Returns {platform: [str]}."""
    out = {}

    def grab(name, f):
        try:
            out[name] = [x for x in f() if x][:12]
        except Exception as e:  # noqa: BLE001
            out[name] = []
            out.setdefault("_errors", {})[name] = type(e).__name__
    grab("douyin", lambda: [x["content"] for x in net.get_json(
        "https://www.douyin.com/aweme/v1/web/search/sug/?device_platform=webapp&aid=6383&channel=channel_pc_web"
        f"&keyword={q(word)}&source=aweme_video_web", "https://www.douyin.com/")["sug_list"]])
    grab("bilibili", lambda: [x["value"] for x in net.get_json(
        f"https://s.search.bilibili.com/main/suggest?func=suggest&suggest_type=accurate&sub_type=tag&main_ver=v1&term={q(word)}",
        "https://www.bilibili.com/")["result"]["tag"]])
    grab("baidu", lambda: [x["q"] for x in net.get_json(f"https://www.baidu.com/sugrec?prod=pc&wd={q(word)}",
                                                        "https://www.baidu.com/").get("g") or []])
    grab("zhihu", lambda: [x["query"] for x in net.get_json(f"https://www.zhihu.com/api/v4/search/suggest?q={q(word)}",
                                                            "https://www.zhihu.com/")["suggest"]])
    return out


def _clean(s):
    return re.sub(r"<[^>]+>", "", s or "")


def bili_search(con, word, order="click", source="keyword"):
    """Bilibili public video search (one page, ~20 results) -> works table. Returns list of dicts."""
    now = int(time.time())
    d = net.bili_signed("/x/web-interface/wbi/search/type",
                        {"search_type": "video", "keyword": word, "order": order, "page": 1})
    out = []
    with con:
        for v in d.get("result") or []:
            wid, akey = str(v["aid"]), str(v.get("mid") or "") or None
            if akey:
                store.put_author(con, "bilibili", akey, "real", nickname=v.get("author"), seen=now)
            dur = sum(int(x) * 60 ** i for i, x in enumerate(reversed(str(v.get("duration") or "0").split(":")))
                      if x.isdigit())
            url = f"https://www.bilibili.com/video/{v.get('bvid')}"
            store.put_work(con, "bilibili", wid, now, akey, "real", kind="video", title=_clean(v.get("title")),
                           description=v.get("description"), url=url,
                           cover_url=("https:" + v["pic"]) if str(v.get("pic", "")).startswith("//") else v.get("pic"),
                           duration_ms=dur * 1000 or None, published_at=v.get("pubdate"))
            store.put_work_snapshot(con, "bilibili", wid, now, likes=v.get("like"), comments=v.get("review"),
                                    collects=v.get("favorites"), plays=v.get("play"), danmaku=v.get("danmaku"))
            store.link_topics(con, "bilibili", wid, [t for t in (v.get("tag") or "").split(",") if t][:12], "tag")
            store.link_topics(con, "bilibili", wid, [word], source)
            out.append({"work_id": wid, "title": _clean(v.get("title")), "author": v.get("author"), "url": url,
                        "plays": v.get("play"), "likes": v.get("like"), "collects": v.get("favorites"),
                        "published_at": v.get("pubdate"), "duration_s": dur})
    return out
