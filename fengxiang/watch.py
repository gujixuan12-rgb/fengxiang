"""Watched keywords: periodically search them on Bilibili (public search, no login) and store the results.
Chart hits for the same keywords are computed on the fly (analysis.keyword_hits)."""
import time

from . import store
from .sources import cn
from .util import log


def tick(con, cfg, force=False):
    w = cfg["watch"]
    kws = w.get("keywords") or []
    if not kws or not w.get("bilibili_search", True):
        return 0
    every = float(w.get("interval_hours") or 6) * 3600
    done = 0
    for kw in kws:
        k = f"watch_bili_{kw}"
        if not force and time.time() - int(store.get_meta(con, k, 0)) < every:
            continue
        store.set_meta(con, k, int(time.time()))
        for order in ("click", "pubdate"):
            try:
                n = len(cn.bili_search(con, kw, order, source="watch"))
                done += 1
            except Exception as e:  # noqa: BLE001
                log(f"watch: Bilibili search {kw!r} failed: {type(e).__name__}: {e}")
                n = 0
            time.sleep(3)
        log(f"watch: searched {kw!r} on Bilibili ({n} newest)")
    return done
