"""Optional plugins (all off by default). Each exposes tick(con, cfg)."""
from . import mediacrawler


def tick(con, cfg):
    p = cfg.get("plugins") or {}
    if (p.get("mediacrawler") or {}).get("enabled"):
        mediacrawler.tick(con, cfg)
