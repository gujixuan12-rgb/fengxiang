"""Overseas sources: public RSS feeds and open APIs only (no login, no paywall bypass).

Titles, links, ranks and public heat numbers only — article bodies are never fetched.
Sources that are known not to work without login (Reddit, Reuters, AP, ...) are deliberately not included.
"""
import datetime as dt
import email.utils
import html
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

from .. import net
from . import Source

RSS_UA = "Mozilla/5.0 (compatible; fengxiang-rss/0.1; +https://github.com/)"


def http(url, accept="*/*", ua=None):
    return net.fetch(url, accept=accept, overseas=True, ua=ua, headers={"Accept-Language": "en;q=0.9"})


def clean(s):
    s = html.unescape(re.sub(r"<[^>]+>", "", s or ""))
    return re.sub(r"\s+", " ", s).strip()


def parse_time(s):
    if not s:
        return None
    s = s.strip()
    try:
        return int(email.utils.parsedate_to_datetime(s).timestamp())
    except (TypeError, ValueError, IndexError):
        pass
    try:
        return int(dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def rss(url, limit=30):
    """RSS 2.0 / RSS 1.0 (RDF) / Atom. Ranked in feed order (= the newsroom's own ordering)."""
    root = ET.fromstring(http(url, "application/rss+xml, application/xml, text/xml", RSS_UA))
    out = []
    for node in root.iter():
        if _local(node.tag) not in ("item", "entry"):
            continue
        f = {}
        for ch in node:
            name = _local(ch.tag)
            if name == "link" and ch.get("href"):
                f.setdefault("link", ch.get("href"))
            elif name in ("title", "link", "pubDate", "date", "updated", "published", "guid") and name not in f:
                f[name] = (ch.text or "").strip()
        title, link = clean(f.get("title")), (f.get("link") or f.get("guid") or "").strip()
        if not title or not link.startswith("http"):
            continue
        t = parse_time(f.get("pubDate") or f.get("date") or f.get("published") or f.get("updated"))
        out.append({"item_key": link.split("?")[0], "title": title, "url": link, "extra": {"t": t}})
        if len(out) >= limit:
            break
    for i, x in enumerate(out, 1):
        x["rank"] = i
    return out


GT = "{https://trends.google.com/trending/rss}"


def google_trends(geo):
    def f(con, key, now):
        root = ET.fromstring(http(f"https://trends.google.com/trending/rss?geo={geo}", "application/rss+xml", RSS_UA))
        out = []
        for item in root.iter("item"):
            title = clean(item.findtext("title"))
            if not title:
                continue
            traffic = item.findtext(GT + "approx_traffic") or ""
            n = int(re.sub(r"[^\d]", "", traffic) or 0)
            news = [clean(x.findtext(GT + "news_item_title")) for x in item.findall(GT + "news_item")]
            out.append({"item_key": title.lower(), "title": title, "heat": n,
                        "url": f"https://trends.google.com/trending?geo={geo}&q=" + urllib.parse.quote(title),
                        "extra": {"traffic": traffic, "ctx": [x for x in news if x][:2]}})
        out.sort(key=lambda x: -x["heat"])        # the feed is ordered by start time; rank by search volume
        out = out[:30]
        for i, x in enumerate(out, 1):
            x["rank"] = i
        return out
    return f


def x_trends(region):
    """X (Twitter) trends via the public aggregator page trends24.in (latest hour card)."""
    def f(con, key, now):
        s = http(f"https://trends24.in/{region}/", "text/html").decode("utf-8", "replace")
        i = s.find("<ol class=trend-card__list")
        if i < 0:
            raise ValueError("trend list not found (page layout changed?)")
        block = s[i:s.find("</ol>", i)]
        out = []
        for m in re.finditer(r'<a href="([^"]+)" class=trend-link>([^<]+)</a>(?:<span class=tweet-count data-count=(\d+))?', block):
            title = clean(m.group(2))
            out.append({"rank": len(out) + 1, "item_key": title.lower(), "title": title,
                        "url": "https://x.com/search?q=" + urllib.parse.quote(title),
                        "heat": int(m.group(3)) if m.group(3) else None})
            if len(out) >= 30:
                break
        return out
    return f


SKIP_WIKI = re.compile(r"^(Main_Page|Special:|Wikipedia:|Portal:|File:|Help:|Talk:|Template:|Category:|User:|"
                       r"Index\.html|-|Undefined|xHamster|XXX|Pornhub|Deaths_in_)", re.I)


def wikipedia(con, key, now):
    """English Wikipedia: most viewed articles yesterday (UTC), official Wikimedia REST API."""
    day = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1)).strftime("%Y/%m/%d")
    d = json.loads(http(f"https://wikimedia.org/api/rest_v1/metrics/pageviews/top/en.wikipedia/all-access/{day}",
                        "application/json", RSS_UA))
    out = []
    for a in d["items"][0]["articles"]:
        name = a["article"]
        if SKIP_WIKI.search(name) or ":" in name:
            continue
        out.append({"rank": len(out) + 1, "item_key": name, "title": name.replace("_", " "), "heat": a["views"],
                    "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(name)})
        if len(out) >= 30:
            break
    return out


def hacker_news(con, key, now):
    ids = json.loads(http("https://hacker-news.firebaseio.com/v0/topstories.json", "application/json"))[:30]
    with ThreadPoolExecutor(6) as ex:
        items = list(ex.map(lambda i: json.loads(http(f"https://hacker-news.firebaseio.com/v0/item/{i}.json",
                                                       "application/json")), ids))
    out = []
    for it in items:
        if not it or not it.get("title"):
            continue
        out.append({"rank": len(out) + 1, "item_key": str(it["id"]), "title": clean(it["title"]), "heat": it.get("score"),
                    "url": f"https://news.ycombinator.com/item?id={it['id']}", "extra": {"comments": it.get("descendants")}})
    return out


def youtube(con, key, now):
    """YouTube trending music videos across countries, from kworb.net's public daily summary.
    heat = number of countries where the video is trending."""
    s = http("https://kworb.net/youtube/trending.html", "text/html").decode("utf-8", "replace")
    out = []
    for m in re.finditer(r'<tr><td>(\d+)</td><td>([^<]*)</td><td class="text"><div><a href="/youtube/trending/video/'
                         r'([\w-]{11})\.html">([^<]+)</a></div></td>\s*<td>(\d+)</td>', s):
        out.append({"rank": len(out) + 1, "item_key": m.group(3), "title": clean(m.group(4)), "heat": int(m.group(5)),
                    "url": f"https://www.youtube.com/watch?v={m.group(3)}", "extra": {"move": m.group(2)}})
        if len(out) >= 30:
            break
    return out


def _media(url):
    return lambda con, key, now: rss(url)


def _t(key, platform, name, name_en, every, fn, geo=None):
    s = Source(key, platform, name, name_en, "trend", "global", "global_trends", every, fn)
    s.geo = geo
    return s


def _m(key, name, name_en, geo, url):
    s = Source(key, key, name, name_en, "media", "global", "global_media", 1200, _media(url))
    s.geo = geo
    return s


SOURCES = [
    _t("gt_us", "google", "Google 美国", "Google Trends US", 900, google_trends("US"), "US"),
    _t("gt_gb", "google", "Google 英国", "Google Trends UK", 900, google_trends("GB"), "GB"),
    _t("gt_jp", "google", "Google 日本", "Google Trends JP", 900, google_trends("JP"), "JP"),
    _t("x_us", "x", "X 美国", "X trends US", 900, x_trends("united-states"), "US"),
    _t("x_jp", "x", "X 日本", "X trends JP", 900, x_trends("japan"), "JP"),
    _t("yt", "youtube", "YouTube 热门音乐", "YouTube trending music", 1800, youtube),
    _t("wiki", "wikipedia", "维基百科", "Wikipedia top views", 3600, wikipedia),
    _t("hn", "hackernews", "Hacker News", "Hacker News", 900, hacker_news),
    _m("bbc", "BBC", "BBC World", "GB", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    _m("nyt", "纽约时报", "New York Times", "US", "https://rss.nytimes.com/services/xml/rss/nyt/HomePage.xml"),
    _m("aljazeera", "半岛电视台", "Al Jazeera", "QA", "https://www.aljazeera.com/xml/rss/all.xml"),
    _m("bloomberg", "彭博", "Bloomberg Markets", "US", "https://feeds.bloomberg.com/markets/news.rss"),
    _m("nikkei", "日经亚洲", "Nikkei Asia", "JP", "https://asia.nikkei.com/rss/feed/nar"),
    _m("npr", "NPR", "NPR", "US", "https://feeds.npr.org/1001/rss.xml"),
    _m("dw", "德国之声", "DW", "DE", "https://rss.dw.com/rdf/rss-en-top"),
    _m("france24", "法国24", "France 24", "FR", "https://www.france24.com/en/rss"),
    _m("sky", "天空新闻", "Sky News", "GB", "https://feeds.skynews.com/feeds/rss/world.xml"),
    _m("japantimes", "日本时报", "Japan Times", "JP", "https://www.japantimes.co.jp/feed/"),
    _m("cnbc", "CNBC", "CNBC", "US", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100727362"),
    _m("wapo", "华盛顿邮报", "Washington Post", "US", "https://feeds.washingtonpost.com/rss/world"),
]
