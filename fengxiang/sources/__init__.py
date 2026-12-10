"""Source registry. Every source is a public chart/feed that needs no login and no key.

A fetch function takes (con, key, now) and returns a list of items:
    {"rank": 1, "item_key": "...", "title": "...", "heat": 123, "url": "...", "extra": {...}}
"""
from dataclasses import dataclass
from typing import Callable

GROUPS = {
    "cn_topic": "国内话题热榜 / China trending searches",
    "cn_video": "B站视频榜 / Bilibili video charts",
    "cn_music": "国内音乐榜 / China music charts",
    "global_trends": "海外平台热榜 / Overseas trends (Google, X, YouTube, Wikipedia, HN)",
    "global_media": "海外主流媒体头条 / Overseas news headlines (official RSS)",
}


@dataclass
class Source:
    key: str
    platform: str
    name: str            # display name (Chinese)
    name_en: str
    kind: str            # topic | video | music | trend | media
    region: str          # cn | global
    group: str
    interval: int        # default seconds between fetches
    fetch: Callable
    geo: str = None      # ISO country code for overseas sources, None = global
    default_on: bool = True   # False = only collected when listed in sources.enable


def all_sources():
    from . import cn, overseas
    return cn.SOURCES + overseas.SOURCES


def by_key():
    return {s.key: s for s in all_sources()}


def enabled(cfg):
    sc = cfg["sources"]
    groups = set(sc.get("groups") or [])
    on = set(sc.get("enable") or [])
    off = set(sc.get("disable") or [])
    out = []
    for s in all_sources():
        if ((s.group in groups and s.default_on) or s.key in on) and s.key not in off:
            out.append(s)
    return out


def interval(cfg, s):
    sc = cfg["sources"]
    v = (sc.get("intervals") or {}).get(s.key, s.interval)
    return max(int(v), int(sc.get("min_interval") or 0))
