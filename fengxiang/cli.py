"""Command line.  python -m fengxiang <command>

  init              create config.yaml and .env in the current folder (from the examples)
  run               collect in the background + serve the dashboard (the normal way to use it)
  collect           fetch every enabled source once, now (--due: only the ones that are due)
  web               only serve the dashboard
  status            health of every source
  sources           list all sources and whether they are enabled
  show <source>     print the latest snapshot of one chart
  leads             print the leads package (what the AI brief starts from) — no model needed
  sug <word>        search suggestions for a word on Douyin / Bilibili / Baidu / Zhihu
  search <word>     Bilibili public search (results are stored)
  brief             write an AI opportunity brief now (needs a model)
  translate         translate overseas headlines now (needs a model)
  llm-test          send one tiny request to the configured model
  import [dir]      import MediaCrawler output (login-based data, see README)
  service <systemd|windows|launchd>   print a ready-made background-service definition
  demo              build ./demo-data with made-up charts and open the dashboard (no network needed)
"""
import argparse
import os
import shutil
import sys
import threading

from . import __version__, config, net, store
from .util import fmt, log, set_timezone, w10k

HERE = os.path.dirname(os.path.abspath(__file__))


def setup(args):
    cfg = config.load(args.config)
    set_timezone(cfg.get("timezone"))
    net.configure(cfg)
    return cfg


def cmd_init(args):
    tpl = os.path.join(HERE, "templates")
    for src, dst in (("config.example.yaml", "config.yaml"), ("env.example", ".env")):
        if os.path.exists(dst) and not args.force:
            print(f"keep existing {dst}")
            continue
        shutil.copy(os.path.join(tpl, src), dst)
        print(f"created {dst}")
    os.makedirs("data", exist_ok=True)
    print("\nNext:  python -m fengxiang collect     (first fetch, ~1-2 minutes)\n"
          "       python -m fengxiang run         (keeps collecting + dashboard at http://127.0.0.1:8765)")


def cmd_run(args):
    from .collector import Loop
    cfg = setup(args)
    loop = Loop(cfg)
    t = threading.Thread(target=loop.run, name="collector", daemon=True)
    t.start()
    log(f"fengxiang {__version__} · data: {cfg.data_dir} · config: {cfg.path or '(built-in defaults)'}")
    try:
        if args.no_web:
            t.join()
        else:
            from .web.server import serve
            serve(cfg)
    except KeyboardInterrupt:
        log("stopping…")
        loop.stop.set()


def cmd_collect(args):
    from . import collector
    cfg = setup(args)
    con = store.connect(cfg.db_path)
    collector.sync_boards(con, cfg)
    only = set(args.only.split(",")) if args.only else None
    ok, bad = collector.tick(con, cfg, force=not args.due, only=only)
    print(f"\n{ok} sources updated, {bad} failed. Data: {cfg.db_path}")
    if bad:
        print("Run `python -m fengxiang status` to see the errors.")


def cmd_web(args):
    from .web.server import serve
    cfg = setup(args)
    try:
        serve(cfg)
    except KeyboardInterrupt:
        pass


def cmd_status(args):
    from . import collector
    cfg = setup(args)
    con = store.connect(cfg.db_path)
    collector.sync_boards(con, cfg)
    for r in collector.status_rows(con, cfg):
        if not r["enabled"] and not r["last_ok"]:
            continue
        flag = "off " if not r["enabled"] else "FAIL" if r["fails"] else "ok  " if r["last_ok"] else "new "
        print(f"{flag} {r['board_key']:18} {r['name']:<14} every {r['interval_s'] // 60:>3}m  last ok {r['last_ok_text']:<12}"
              f" {r['last_n'] or 0:>4} items  {(r['last_err'] or '')[:70]}")
    n = con.execute("SELECT COUNT(*), COUNT(DISTINCT board_key || captured_at) FROM board_items").fetchone()
    print(f"\nhistory: {n[1]} snapshots, {n[0]} rows · works: "
          f"{con.execute('SELECT COUNT(*) FROM works').fetchone()[0]} · db: {cfg.db_path}")


def cmd_sources(args):
    from . import sources
    cfg = setup(args)
    en = {s.key for s in sources.enabled(cfg)}
    for g, desc in sources.GROUPS.items():
        print(f"\n[{g}] {desc}")
        for s in sources.all_sources():
            if s.group == g:
                print(f"  {'on ' if s.key in en else 'off'}  {s.key:18} {s.name} / {s.name_en}  "
                      f"(every {sources.interval(cfg, s) // 60} min)")


def cmd_show(args):
    from . import analysis
    cfg = setup(args)
    con = store.connect(cfg.db_path)
    b = con.execute("SELECT * FROM boards WHERE board_key = ? OR name = ?", (args.source, args.source)).fetchone()
    if not b:
        sys.exit("unknown source; see `python -m fengxiang sources`")
    t, rows = analysis.latest(con, b["board_key"])
    if not t:
        sys.exit("no data yet; run `python -m fengxiang collect` first")
    tr = analysis.translations(con, cfg)
    print(f"{b['name']} · {fmt(t)}")
    for r in rows[: args.n]:
        extra = f"  ({tr[r['title']]})" if tr.get(r["title"]) else ""
        print(f"{r['rank']:>3}  {w10k(r['heat']) if r['heat'] else '':>8}  {r['title']}{extra}")


def cmd_leads(args):
    from . import analysis
    cfg = setup(args)
    print(analysis.leads(store.connect(cfg.db_path), cfg))


def cmd_sug(args):
    from .sources import cn
    setup(args)
    for p, words in cn.suggestions(args.word).items():
        if not p.startswith("_"):
            print(f"{p:9} " + "; ".join(words) if words else f"{p:9} (nothing)")


def cmd_search(args):
    from .sources import cn
    cfg = setup(args)
    rows = cn.bili_search(store.connect(cfg.db_path), args.word, args.order)
    for r in rows:
        print(f"{w10k(r['plays']):>8} plays  {w10k(r['likes']):>7} likes  {fmt(r['published_at'], '%Y-%m-%d')}  "
              f"{r['title']} | {r['author']}\n          {r['url']}")


def cmd_brief(args):
    from . import brief, llm
    cfg = setup(args)
    if args.no_dig:
        cfg["brief"]["dig_queries"] = 0
    if not llm.available(cfg):
        sys.exit("No model configured. Put FENGXIANG_LLM_API_KEY (or OPENAI_API_KEY / ANTHROPIC_API_KEY) in .env, "
                 "or set llm.base_url to a local server such as Ollama. See README.")
    try:
        r = brief.generate(store.connect(cfg.db_path), cfg, progress=log)
    except llm.LLMError as e:
        sys.exit(f"brief failed: {e}")
    print(f"\n{r['title']}\n  {r['html']}\n  {r['md']}")


def cmd_translate(args):
    from . import llm, translate
    cfg = setup(args)
    if not llm.available(cfg):
        sys.exit("No model configured (see README: AI features).")
    print(f"translated {translate.tick(store.connect(cfg.db_path), cfg, force=True)} titles")


def cmd_llm_test(args):
    from . import llm
    cfg = setup(args)
    if not llm.available(cfg):
        sys.exit("No model configured (see README: AI features).")
    print("model:", llm.describe(cfg))
    try:
        print("reply:", llm.chat(cfg, "Reply with exactly one word.", "Say: ready").strip()[:200])
    except llm.LLMError as e:
        sys.exit(f"failed: {e}")


def cmd_import(args):
    from .plugins import mediacrawler
    cfg = setup(args)
    root = args.dir or cfg.resolve(cfg["plugins"]["mediacrawler"].get("data_dir"))
    if not root or not os.path.isdir(root):
        sys.exit("give a MediaCrawler data folder: python -m fengxiang import <dir>  (or set plugins.mediacrawler.data_dir)")
    files, rows, failed = mediacrawler.import_dir(store.connect(cfg.db_path), root)
    print(f"imported {files} files, {rows} rows, {failed} failed")


SERVICE = {
    "systemd": """# ~/.config/systemd/user/fengxiang.service
# then: systemctl --user daemon-reload && systemctl --user enable --now fengxiang
#       loginctl enable-linger $USER     (keep running after logout)
[Unit]
Description=Fengxiang trending radar
After=network-online.target

[Service]
WorkingDirectory={cwd}
ExecStart={py} -m fengxiang run
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
""",
    "windows": """REM Windows: register a task that starts at logon and restarts on failure (run in cmd.exe)
schtasks /Create /TN "Fengxiang" /SC ONLOGON /RL LIMITED /F /TR "cmd /c cd /d \\"{cwd}\\" && \\"{py}\\" -m fengxiang run >> data\\service.log 2>&1"
REM start now:   schtasks /Run /TN "Fengxiang"
REM remove:      schtasks /Delete /TN "Fengxiang" /F
""",
    "launchd": """<?xml version="1.0" encoding="UTF-8"?>
<!-- save as ~/Library/LaunchAgents/io.github.fengxiang.plist
     then: launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/io.github.fengxiang.plist -->
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>io.github.fengxiang</string>
  <key>ProgramArguments</key><array><string>{py}</string><string>-m</string><string>fengxiang</string><string>run</string></array>
  <key>WorkingDirectory</key><string>{cwd}</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>{cwd}/data/service.log</string>
  <key>StandardErrorPath</key><string>{cwd}/data/service.log</string>
</dict></plist>
""",
}


def cmd_demo(args):
    from . import demo
    cfg = setup(args)
    cfg["data_dir"] = os.path.abspath(args.dir)
    cfg["brief"]["output_dir"] = os.path.join(cfg["data_dir"], "briefs")
    path = demo.build(cfg)
    print(f"demo database (all data made up): {path}")
    if args.no_web:
        return
    from .web.server import serve
    try:
        serve(cfg)
    except KeyboardInterrupt:
        pass


def cmd_service(args):
    print(SERVICE[args.kind].format(cwd=os.getcwd(), py=sys.executable))


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m fengxiang", description="风向台 Fengxiang — trending radar for creators",
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("\n", 2)[2])
    p.add_argument("-c", "--config", help="config file (default: ./config.yaml, or $FENGXIANG_CONFIG)")
    p.add_argument("-V", "--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("init")
    s.add_argument("--force", action="store_true", help="overwrite existing config.yaml / .env")
    s.set_defaults(fn=cmd_init)
    s = sub.add_parser("run")
    s.add_argument("--no-web", action="store_true", help="collect only, no dashboard")
    s.set_defaults(fn=cmd_run)
    s = sub.add_parser("collect")
    s.add_argument("--due", action="store_true", help="only sources whose interval has passed")
    s.add_argument("--only", help="comma-separated source keys")
    s.set_defaults(fn=cmd_collect)
    sub.add_parser("web").set_defaults(fn=cmd_web)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("sources").set_defaults(fn=cmd_sources)
    s = sub.add_parser("show")
    s.add_argument("source")
    s.add_argument("-n", type=int, default=30)
    s.set_defaults(fn=cmd_show)
    sub.add_parser("leads").set_defaults(fn=cmd_leads)
    s = sub.add_parser("sug")
    s.add_argument("word")
    s.set_defaults(fn=cmd_sug)
    s = sub.add_parser("search")
    s.add_argument("word")
    s.add_argument("--order", default="click", choices=["click", "pubdate", "totalrank"])
    s.set_defaults(fn=cmd_search)
    s = sub.add_parser("brief")
    s.add_argument("--no-dig", action="store_true", help="skip the follow-up searches (one model call only)")
    s.set_defaults(fn=cmd_brief)
    sub.add_parser("translate").set_defaults(fn=cmd_translate)
    sub.add_parser("llm-test").set_defaults(fn=cmd_llm_test)
    s = sub.add_parser("import")
    s.add_argument("dir", nargs="?")
    s.set_defaults(fn=cmd_import)
    s = sub.add_parser("demo")
    s.add_argument("--dir", default="demo-data")
    s.add_argument("--no-web", action="store_true")
    s.set_defaults(fn=cmd_demo)
    s = sub.add_parser("service")
    s.add_argument("kind", choices=list(SERVICE))
    s.set_defaults(fn=cmd_service)
    args = p.parse_args(argv)
    if not getattr(args, "fn", None):
        p.print_help()
        return
    args.fn(args)
