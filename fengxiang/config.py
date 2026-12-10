"""Configuration: built-in defaults <- config.yaml <- environment variables.

Zero-config works: with no config file at all, every public (no-login, no-key) source is on,
data goes to ./data and the dashboard listens on 127.0.0.1:8765.
"""
import copy
import os

try:
    import yaml
except ImportError:  # pragma: no cover - pyyaml is in requirements.txt
    yaml = None

DEFAULTS = {
    "data_dir": "./data",
    "timezone": "",                 # e.g. Asia/Shanghai; empty = this computer's local time
    "retention_days": 14,           # board history older than this is deleted (0 = keep forever)
    "network": {
        "proxy": "",                # used for every request, e.g. http://127.0.0.1:7890
        "proxy_overseas": "",       # only for overseas sources (Google/X/YouTube/media); falls back to proxy
        "use_env_proxy": True,      # honour HTTPS_PROXY / HTTP_PROXY when the two above are empty
        "timeout": 25,
        "user_agent": "",
    },
    "sources": {
        # groups: cn_topic, cn_video, cn_music, global_trends, global_media
        "groups": ["cn_topic", "cn_video", "cn_music", "global_trends", "global_media"],
        "enable": [],               # extra individual source keys
        "disable": [],              # individual source keys to switch off
        "intervals": {},            # per-source interval override in seconds, e.g. {weibo_hot: 900}
        "min_interval": 300,        # nothing is fetched more often than this
        "follow_bilibili": True,    # keep re-measuring Bilibili videos for 14 days after they leave a chart
    },
    "watch": {
        "keywords": [],             # highlighted on every chart; also searched on Bilibili
        "bilibili_search": True,
        "interval_hours": 6,
    },
    "llm": {
        "provider": "openai",       # openai (any OpenAI-compatible API) | anthropic
        "base_url": "",
        "model": "",
        "api_key": "",              # better: put it in .env as FENGXIANG_LLM_API_KEY / OPENAI_API_KEY / ANTHROPIC_API_KEY
        "max_tokens": 16000,
        "timeout": 300,
        "extra_body": {},           # merged into every request body, e.g. {temperature: 0.3} or {reasoning_effort: minimal}
    },
    "brief": {
        "enabled": "auto",          # auto = on when an LLM is configured
        "language": "zh",           # zh | en
        "schedule": "18:00",        # daily time (local) for the automatic brief; "" = only manual
        "output_dir": "",           # default <data_dir>/briefs
        "dig_queries": 4,           # how many follow-up searches the model may ask for
        "persona": "",
    },
    "translate": {
        "enabled": "auto",          # translate overseas headlines with the LLM (auto = when an LLM is configured)
        "target": "zh",
        "batch": 30,
        "max_per_round": 200,
    },
    "web": {"host": "127.0.0.1", "port": 8765},
    "plugins": {
        "mediacrawler": {
            "enabled": False,
            "data_dir": "",         # MediaCrawler's data folder (json or jsonl output)
            "interval_minutes": 30,
            "run_command": "",      # optional: command run before each import, {keyword} is replaced
            "run_cwd": "",
            "run_timeout": 900,
        },
    },
}

ENV_MAP = {
    "FENGXIANG_DATA_DIR": ("data_dir",),
    "FENGXIANG_PROXY": ("network", "proxy"),
    "FENGXIANG_PROXY_OVERSEAS": ("network", "proxy_overseas"),
    "FENGXIANG_WEB_HOST": ("web", "host"),
    "FENGXIANG_WEB_PORT": ("web", "port"),
    "FENGXIANG_LLM_PROVIDER": ("llm", "provider"),
    "FENGXIANG_LLM_BASE_URL": ("llm", "base_url"),
    "FENGXIANG_LLM_MODEL": ("llm", "model"),
    "FENGXIANG_LLM_API_KEY": ("llm", "api_key"),
    "FENGXIANG_BRIEF_LANGUAGE": ("brief", "language"),
    "FENGXIANG_TIMEZONE": ("timezone",),
}


def load_dotenv(path):
    """Minimal .env reader (KEY=VALUE per line). Existing environment variables win."""
    if not path or not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip()
            if k.startswith("export "):
                k = k[7:].strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            if k and k not in os.environ:
                os.environ[k] = v


def merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        elif v is not None:
            out[k] = v
    return out


class Config(dict):
    """dict with attribute-free helpers; cfg.path is the config file (or None)."""
    path = None
    base_dir = "."

    def resolve(self, p):
        if not p:
            return p
        p = os.path.expanduser(str(p))
        return p if os.path.isabs(p) else os.path.normpath(os.path.join(self.base_dir, p))

    @property
    def data_dir(self):
        return self.resolve(self["data_dir"])

    @property
    def db_path(self):
        return os.path.join(self.data_dir, "fengxiang.db")

    @property
    def brief_dir(self):
        return self.resolve(self["brief"]["output_dir"]) or os.path.join(self.data_dir, "briefs")


def find_config(explicit=None):
    for p in (explicit, os.environ.get("FENGXIANG_CONFIG"), "config.yaml", "config.yml"):
        if p and os.path.isfile(p):
            return os.path.abspath(p)
    if explicit:
        raise SystemExit(f"config file not found: {explicit}")
    return None


def load(explicit=None):
    path = find_config(explicit)
    base_dir = os.path.dirname(path) if path else os.getcwd()
    load_dotenv(os.path.join(base_dir, ".env"))
    user = {}
    if path:
        if yaml is None:
            raise SystemExit("pyyaml is not installed: pip install -r requirements.txt")
        with open(path, encoding="utf-8") as f:
            user = yaml.safe_load(f) or {}
        if not isinstance(user, dict):
            raise SystemExit(f"{path}: top level must be a mapping")
    cfg = Config(merge(DEFAULTS, user))
    cfg.path, cfg.base_dir = path, base_dir
    for env, keys in ENV_MAP.items():
        v = os.environ.get(env)
        if v not in (None, ""):
            d = cfg
            for k in keys[:-1]:
                d = d[k]
            d[keys[-1]] = int(v) if keys[-1] == "port" else v
    cfg["web"]["port"] = int(cfg["web"]["port"])
    for k in ("keywords",):
        cfg["watch"][k] = [str(x).strip() for x in cfg["watch"].get(k) or [] if str(x).strip()]
    return cfg
