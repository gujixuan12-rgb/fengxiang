"""Offline tests (no network). Run: python -m unittest discover -s tests"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from fengxiang import analysis, brief, config, store  # noqa: E402
from fengxiang.plugins import mediacrawler  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures", "mediacrawler")


def fake_cfg(tmp):
    cfg = config.Config(config.merge(config.DEFAULTS, {"data_dir": tmp}))
    cfg.base_dir = tmp
    return cfg


def seed(con, now):
    """Two made-up chart snapshots, one hour apart, on three made-up charts."""
    with con:
        for key, name in (("douyin_hot", "抖音热榜"), ("weibo_hot", "微博热搜"), ("baidu_hot", "百度热搜")):
            con.execute("INSERT OR REPLACE INTO boards (board_key, platform, name, kind, region, interval_s, last_ok, last_n) "
                        "VALUES (?,?,?,?,?,?,?,?)", (key, key.split("_")[0], name, "topic", "cn", 600, now, 3))
        rows = {
            "douyin_hot": ["示例城市迎来第一场雪", "样例新品手机发布会", "某某样例话题"],
            "weibo_hot": ["示例城市迎来今年第一场雪", "另一个样例话题", "样例新品手机发布会定档"],
            "baidu_hot": ["示例城市第一场雪来了", "样例话题三", "样例话题四"],
        }
        for key, titles in rows.items():
            for t, order in ((now - 3600, titles[::-1]), (now, titles)):
                for i, title in enumerate(order, 1):
                    con.execute("INSERT INTO board_items VALUES (?,?,?,?,?,?,?,?)",
                                (key, t, i, title, title, 1000 * (4 - i), "https://example.com/", None))


class T(unittest.TestCase):
    def test_parse_count(self):
        self.assertEqual(store.parse_count("1.8万"), (18000, 1))
        self.assertEqual(store.parse_count("10万+"), (100000, 1))
        self.assertEqual(store.parse_count("1,399,331"), (1399331, 0))
        self.assertEqual(store.parse_count(8481), (8481, 0))
        self.assertEqual(store.to_sec(1767229200000), 1767229200)

    def test_topic_matching(self):
        a, b = analysis.tokens("示例城市迎来第一场雪"), analysis.tokens("示例城市第一场雪来了")
        self.assertTrue(analysis.same_topic(a, b))
        self.assertFalse(analysis.same_topic(a, analysis.tokens("样例新品手机发布会")))
        self.assertTrue(analysis.same_topic(analysis.tokens("Fed cuts interest rates again"),
                                            analysis.tokens("Stocks rally as Fed cuts rates")))

    def test_templates_in_sync(self):
        for a, b in (("config.example.yaml", "config.example.yaml"), (".env.example", "env.example")):
            with open(os.path.join(ROOT, a), encoding="utf-8") as f1, \
                    open(os.path.join(ROOT, "fengxiang", "templates", b), encoding="utf-8") as f2:
                self.assertEqual(f1.read(), f2.read(), a)

    def test_example_config_loads(self):
        import yaml
        with open(os.path.join(ROOT, "config.example.yaml"), encoding="utf-8") as f:
            user = yaml.safe_load(f)
        merged = config.merge(config.DEFAULTS, user)
        self.assertEqual(set(merged), set(config.DEFAULTS))

    def test_pipeline_and_web(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = fake_cfg(tmp)
            con = store.connect(cfg.db_path)
            now = int(time.time())
            seed(con, now)
            cs = analysis.cross_topics(con, ["douyin_hot", "weibo_hot", "baidu_hot"])
            self.assertEqual(len(cs[0]["boards"]), 3)          # the snow story is on all three
            files, rows, failed = mediacrawler.import_dir(con, FIX, quiet=True)
            self.assertEqual((files, failed), (3, 0))
            self.assertEqual(con.execute("SELECT COUNT(*) FROM works").fetchone()[0], 3)
            self.assertEqual(mediacrawler.import_dir(con, FIX, quiet=True)[0], 0)   # unchanged files skipped
            text = analysis.leads(con, cfg)
            self.assertIn("示例城市", text)
            r = brief.save(con, cfg, "# 商机简报 · 测试\n\n## 机会 1：示例\n- **把握**：低\n- [链接](https://example.com)", "test")
            self.assertTrue(os.path.isfile(r["html"]))
            con.close()

            from http.server import ThreadingHTTPServer
            from fengxiang.web.server import App, make_handler
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(cfg)))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{httpd.server_address[1]}"
            op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            try:
                self.assertIn("风向台", op.open(base + "/").read().decode("utf-8"))
                ov = json.loads(op.open(base + "/api/overview?region=cn").read())
                self.assertEqual(ov["clusters"][0]["n"], 3)
                bd = json.loads(op.open(base + "/api/boards?region=cn").read())
                self.assertEqual(len(bd["boards"]), 3)
                self.assertEqual(len(json.loads(op.open(base + "/api/briefs").read())["briefs"]), 1)
                self.assertIn("<h1>", op.open(base + "/briefs/1").read().decode("utf-8"))
                for p in ("/api/status", "/api/music", "/api/watch", "/api/history?board=douyin_hot&item=x"):
                    json.loads(op.open(base + p).read())
            finally:
                httpd.shutdown()


if __name__ == "__main__":
    unittest.main()
