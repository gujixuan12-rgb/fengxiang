"""HTTP helpers (standard library only). Proxy comes from config, never from system tools."""
import hashlib
import http.cookiejar
import json
import re
import threading
import time
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

_settings = {"proxy": "", "proxy_overseas": "", "use_env": True, "timeout": 25, "ua": UA}
_openers = {}
_lock = threading.Lock()
_jar = http.cookiejar.CookieJar()


def configure(cfg):
    n = cfg["network"]
    _settings.update(proxy=n.get("proxy") or "", proxy_overseas=n.get("proxy_overseas") or "",
                     use_env=bool(n.get("use_env_proxy", True)), timeout=int(n.get("timeout") or 25),
                     ua=n.get("user_agent") or UA)
    _openers.clear()


def _opener(overseas):
    p = (_settings["proxy_overseas"] or _settings["proxy"]) if overseas else _settings["proxy"]
    key = p or ("env" if _settings["use_env"] else "direct")
    with _lock:
        if key not in _openers:
            if p:
                ph = urllib.request.ProxyHandler({"http": p, "https": p})
            elif _settings["use_env"]:
                ph = urllib.request.ProxyHandler()          # reads HTTP(S)_PROXY / NO_PROXY
            else:
                ph = urllib.request.ProxyHandler({})
            _openers[key] = urllib.request.build_opener(ph, urllib.request.HTTPCookieProcessor(_jar))
        return _openers[key]


def fetch(url, referer=None, accept="*/*", overseas=False, data=None, headers=None, timeout=None, ua=None):
    u = urllib.parse.urlparse(url)
    h = {"User-Agent": ua or _settings["ua"], "Accept": accept,
         "Referer": referer or f"{u.scheme}://{u.netloc}/", "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h)
    with _opener(overseas).open(req, timeout=timeout or _settings["timeout"]) as r:
        return r.read()


def get_json(url, referer=None, overseas=False, **kw):
    return json.loads(fetch(url, referer, "application/json, text/plain, */*", overseas, **kw).decode("utf-8", "replace"))


def get_text(url, referer=None, overseas=False, **kw):
    return fetch(url, referer, "text/html,application/xhtml+xml,*/*", overseas, **kw).decode("utf-8", "replace")


# ---------- Bilibili: visitor cookie + WBI signature (public algorithm) ----------

_bili = {"ready": 0, "wbi": None, "wbi_t": 0}


def bili(path):
    """Bilibili web API. Visit the home page once first to get a visitor cookie, otherwise paging gets refused."""
    if time.time() - _bili["ready"] > 6 * 3600:
        try:
            fetch("https://www.bilibili.com/")
        except Exception:
            pass
        _bili["ready"] = time.time()
    r = get_json("https://api.bilibili.com" + path, "https://www.bilibili.com/")
    if r.get("code") != 0:
        raise RuntimeError(f"bilibili code {r.get('code')} {r.get('message')}")
    return r["data"]


_WBI_TAB = [46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39,
            12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63,
            57, 62, 11, 36, 20, 34, 44, 52]


def bili_signed(path, params):
    """Endpoints such as search need a WBI signature: two keys from /nav, shuffled, MD5 with the sorted query."""
    if not _bili["wbi"] or time.time() - _bili["wbi_t"] > 3600:
        nav = get_json("https://api.bilibili.com/x/web-interface/nav", "https://www.bilibili.com/")["data"]["wbi_img"]
        raw = nav["img_url"].rsplit("/", 1)[1].split(".")[0] + nav["sub_url"].rsplit("/", 1)[1].split(".")[0]
        _bili["wbi"], _bili["wbi_t"] = "".join(raw[i] for i in _WBI_TAB)[:32], time.time()
    p = dict(params, wts=int(time.time()))
    qs = urllib.parse.urlencode(sorted((k, re.sub(r"[!'()*]", "", str(v))) for k, v in p.items()))
    return bili(f"{path}?{qs}&w_rid=" + hashlib.md5((qs + _bili["wbi"]).encode()).hexdigest())
