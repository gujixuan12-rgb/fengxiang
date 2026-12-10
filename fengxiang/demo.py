"""Demo data: a database full of made-up charts so you can see the dashboard without any network access.

    python -m fengxiang demo            -> builds ./demo-data and serves it on the configured port
Every title, video, song and creator in here is invented. Nothing is fetched.
"""
import json
import os
import random
import time
import urllib.parse

from . import brief, collector, sources, store

CN_TOPICS = [
    # (base title, boards it appears on, rank on best board, minutes ago it first appeared)
    ("南方多地迎来今冬首场降雪", "douyin weibo baidu toutiao kuaishou zhihu qqnews bili", 1, 420),
    ("国产大模型发布新一代版本", "weibo baidu toutiao zhihu bili qqnews", 2, 300),
    ("春运火车票今天开始发售", "douyin weibo baidu toutiao kuaishou qqnews", 3, 380),
    ("故宫初雪美景刷屏", "douyin weibo kuaishou bili", 2, 200),
    ("年度十大网络流行语出炉", "weibo baidu zhihu bili toutiao", 4, 260),
    ("冰雪大世界正式开园", "douyin kuaishou baidu toutiao", 5, 150),
    ("机器狗表演后空翻走红", "douyin bili kuaishou", 3, 45),
    ("跨年晚会节目单官宣", "weibo douyin baidu", 6, 120),
    ("动画电影票房突破十亿", "weibo bili baidu toutiao", 7, 330),
    ("冬至吃饺子还是吃汤圆", "douyin weibo zhihu", 8, 90),
    ("新款折叠屏手机正式发布", "weibo baidu toutiao", 9, 240),
    ("考研倒计时最后十天", "weibo zhihu bili", 10, 400),
    ("猫咪学会自己开冰箱门", "douyin kuaishou", 4, 30),
    ("程序员用AI做了个小游戏", "bili zhihu", 5, 60),
    ("自制烤红薯的正确方法", "douyin kuaishou", 9, 350),
    ("星空延时摄影一夜爆火", "bili douyin", 11, 25),
    ("羽毛球公开赛决赛今晚开打", "weibo baidu qqnews", 12, 180),
    ("年终奖到底该怎么花", "zhihu weibo", 6, 410),
    ("冬季喝什么汤最暖身", "douyin toutiao", 14, 300),
    ("城市地铁新线路今日开通", "baidu toutiao qqnews", 13, 210),
]
SOLO = {
    "douyin": ["变装挑战新玩法", "雪地里的柯基", "一分钟学会手账排版", "外卖小哥的暖心瞬间", "冬日穿搭公式"],
    "weibo": ["今天你堆雪人了吗", "被这段对话笑到", "打工人的周四", "这届网友太会起名了"],
    "bili": ["鬼畜区年度盘点", "原神新角色PV", "手工耿新作", "百大UP主名单", "国创动画定档"],
    "kuaishou": ["东北大集", "农村过年杀年猪", "老铁的冰雕手艺"],
    "baidu": ["今日油价", "天气预报", "冬至是几月几号"],
    "toutiao": ["退休金调整细则", "新能源车冬季续航"],
    "zhihu": ["如何评价这部电影的结局？", "为什么冬天更容易犯困？", "35岁转行做程序员晚吗？"],
    "qqnews": ["多地发布寒潮预警", "高铁票价新规"],
}
BOARD_OF = {"douyin": "douyin_hot", "weibo": "weibo_hot", "bili": "bili_hot", "kuaishou": "kuaishou_hot",
            "baidu": "baidu_hot", "toutiao": "toutiao_hot", "zhihu": "zhihu_hot", "qqnews": "qqnews_hot"}
VARIANT = {"douyin": "{}", "weibo": "{}", "bili": "{}", "kuaishou": "{}了", "baidu": "{}", "toutiao": "{}",
           "zhihu": "如何看待{}？", "qqnews": "{}"}

GLOBAL = [
    ("Heavy snow grounds flights across northern Europe", "北欧大雪致航班大面积停飞", "gt_gb x_us demo_media_a demo_media_b demo_media_c", 1),
    ("Open-source AI model tops coding benchmark", "开源 AI 模型登顶编程评测", "hn x_us gt_us demo_media_b", 1),
    ("Space agency sets date for crewed lunar flyby", "航天局公布载人绕月飞行日期", "gt_us wiki demo_media_a demo_media_c", 2),
    ("Record crowds at winter lantern festival", "冬季灯会人流创纪录", "x_jp gt_jp demo_media_c", 2),
    ("Indie game studio hits one million sales", "独立游戏工作室销量破百万", "hn x_us", 3),
    ("Marathon world record broken in Valencia", "瓦伦西亚马拉松打破世界纪录", "gt_us x_us demo_media_a", 3),
    ("New species of glowing mushroom discovered", "新发现一种会发光的蘑菇", "wiki demo_media_b", 4),
]
TRENDS = {
    "gt_us": ["holiday travel", "snow day", "lunar flyby", "marathon record", "gift ideas", "coding benchmark"],
    "gt_gb": ["heavy snow", "flight delays", "christmas markets", "football results"],
    "gt_jp": ["lantern festival", "年末ジャンボ", "雪予報", "紅白"],
    "x_us": ["#WinterVibes", "#IndieDev", "#SnowDay", "#AIcoding", "Marathon WR"],
    "x_jp": ["#冬の風物詩", "#イルミネーション", "#年末"],
    "yt": ["Winter Song (Official Video)", "Lo-fi beats to study to", "Midnight Drive - Synth Mix"],
    "wiki": ["Moon", "Lantern Festival", "Marathon world record progression", "Bioluminescence"],
    "hn": ["Show HN: I built a weather app in a weekend", "Why SQLite is enough", "The art of small tools"],
}
VIDEOS = [
    ("用 3 分钟讲清楚雪花为什么是六边形", "冷知识研究所", "知识", 2_860_000),
    ("我做了一个会自己下棋的机械臂", "造物实验室", "科技", 1_920_000),
    ("全网最治愈的雪地露营 vlog", "山野日记", "生活", 1_540_000),
    ("一人一猫的冬日厨房：番茄牛腩", "小满的厨房", "美食", 1_310_000),
    ("国风动画短片《灯》", "青灯动画组", "动画", 1_180_000),
    ("这首歌我练了 100 天", "弹唱少年阿木", "音乐", 980_000),
    ("独立游戏开发第 365 天", "像素工坊", "游戏", 910_000),
    ("十分钟看懂芯片是怎么造出来的", "硬核拆解", "知识", 870_000),
    ("北方小城的早市有多热闹", "城市漫游记", "生活", 760_000),
    ("给狗子做了一个雪橇", "柯基阿福", "动物", 690_000),
    ("把老房子改造成工作室", "旧物新生", "生活", 640_000),
    ("用纸板复刻一台老式相机", "手作控", "科技", 580_000),
]
SONGS = ["晚风邮差 - 林间乐队", "雪落下的声音 - 白夜", "冬日限定 - 橘子汽水", "人间烟火 - 小鹿", "长路漫漫 - 北岛之南",
         "星河入梦 - 夏至未至", "旧时光 - 陈小满", "灯火阑珊 - 青柠", "下一站晴天 - 阿远", "慢慢来 - 鲸鱼岛"]

FILL_N = ["早餐", "通勤", "周末", "露营", "健身", "读书", "咖啡", "面包", "绿植", "书桌", "围巾", "火锅", "滑雪", "电影",
          "宠物", "手账", "骑行", "烘焙", "收纳", "城市"]
FILL_S = ["怎么选", "打卡", "攻略", "清单", "挑战", "日常", "合集", "测评", "小技巧", "新玩法"]

FILL_EN = [("City opens its first rooftop forest park", "城市首座屋顶森林公园开放"),
           ("Museum digitises ten thousand old maps", "博物馆把一万张古地图数字化"),
           ("Ferry service returns after twenty years", "停航二十年的渡轮恢复运营"),
           ("Students build a solar-powered library bus", "学生造出太阳能图书馆巴士"),
           ("Bakery chain switches to recycled packaging", "连锁面包店改用回收包装"),
           ("Orchestra performs inside an ice cave", "交响乐团在冰洞里演出"),
           ("Volunteers plant a million mangrove seedlings", "志愿者种下百万株红树林幼苗"),
           ("Night train route links three capitals", "夜行列车连接三座首都"),
           ("Chess prodigy wins junior championship", "国际象棋神童夺得青少年冠军"),
           ("Robot lawnmowers spark garden debate", "割草机器人引发花园争论"),
           ("Bookshop survives thanks to online fans", "网友接力救活一家老书店"),
           ("Researchers map whale songs across oceans", "研究者绘制全球鲸歌地图"),
           ("Cycling lanes double in coastal town", "海滨小镇自行车道翻倍"),
           ("Astronomers spot unusually bright comet", "天文学家发现一颗格外明亮的彗星"),
           ("Craft fair draws record number of makers", "手工市集参展人数创纪录"),
           ("Teenager restores vintage arcade machines", "少年修复老式街机"),
           ("Village festival celebrates first harvest", "村庄节日庆祝第一次丰收"),
           ("Weather service upgrades storm alerts", "气象部门升级风暴预警"),
           ("Pianist plays every station of the subway", "钢琴家在每个地铁站演奏"),
           ("Zoo welcomes twin red panda cubs", "动物园迎来双胞胎小熊猫"),
           ("Startup turns coffee grounds into bricks", "初创公司把咖啡渣做成砖"),
           ("Lighthouse becomes a tiny public library", "灯塔改造成迷你图书馆"),
           ("Marathon volunteers break attendance record", "马拉松志愿者人数创新高"),
           ("Photographer captures rare snow leopard", "摄影师拍到罕见雪豹")]

DEMO_BRIEF = """# 商机简报 · 示例

## 一句话结论
「初雪」是今天全网最大的公共话题（8 个平台同时在榜），适合用 2 分钟以内的科普动画切入“雪花为什么是六边形”；其次关注“机器狗后空翻”带起的机器人科普需求。

## 机会 1：用 2 分钟动画讲清“雪花为什么是六边形”
- **现在发生了什么**：「南方多地迎来今冬首场降雪」同时出现在 8 个平台热榜，最高第 1 名，已在榜 7 小时。（示例数据）
- **查到的**：搜索联想里“雪花形状”“雪花为什么是六边形”排在前列；B站同题材头部作品多为两年前发布，近一个月新作很少。（示例数据）
- **空档在哪**：大家在搜“为什么”，但现有内容以实拍为主，缺少可视化讲解。
- **建议怎么做**：B站 + 抖音，90–150 秒，竖屏动画；标题方向：《雪花为什么都是六个角？》《放大 100 倍看一片雪花》
- **时间窗口**：降雪话题通常持续 2–3 天，本周内发布。
- **风险**：同类账号可能当天跟进，越早越好。
- **把握**：中——需求明确，但窗口短。

## 机会 2：机器人科普短片
- **现在发生了什么**：「机器狗表演后空翻走红」45 分钟前首次上榜，抖音第 3。（示例数据）
- **建议怎么做**：拆解“机器狗如何保持平衡”，60 秒以内。
- **把握**：低——话题刚起，还要再观察一轮。

## 热门配乐
- 「晚风邮差」「雪落下的声音」同时在 3 个平台的飙升榜上（示例数据），适合冬日氛围的片子。

## 这次没查清的
- 这是演示用的示例简报，所有数字均为虚构。
"""


def cover(i, title):
    hues = [18, 200, 152, 280, 340, 45, 230, 100, 0, 170, 260, 60]
    h = hues[i % len(hues)]
    svg = (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 320 180'><defs><linearGradient id='g' x1='0' y1='0' x2='1' y2='1'>"
           f"<stop offset='0' stop-color='hsl({h},70%,55%)'/><stop offset='1' stop-color='hsl({(h + 40) % 360},70%,25%)'/>"
           f"</linearGradient></defs><rect width='320' height='180' fill='url(#g)'/>"
           f"<circle cx='250' cy='50' r='70' fill='rgba(255,255,255,.12)'/>"
           f"<text x='18' y='160' font-size='22' font-family='sans-serif' font-weight='700' fill='white'>{title[:10]}</text></svg>")
    return "data:image/svg+xml;charset=utf-8," + urllib.parse.quote(svg)


def build(cfg, seed=7):
    rnd = random.Random(seed)
    os.makedirs(cfg.data_dir, exist_ok=True)
    if os.path.exists(cfg.db_path):
        os.remove(cfg.db_path)
    con = store.connect(cfg.db_path)
    collector.sync_boards(con, cfg)
    now = int(time.time()) // 600 * 600
    with con:
        for k, name in (("demo_media_a", "示例媒体 A"), ("demo_media_b", "示例媒体 B"), ("demo_media_c", "示例媒体 C")):
            con.execute("INSERT OR REPLACE INTO boards (board_key, platform, name, kind, region, interval_s) VALUES (?,?,?,?,?,?)",
                        (k, k, name, "media", "global", 1200))
        con.execute("DELETE FROM boards WHERE region = 'global' AND kind = 'media' AND board_key NOT LIKE 'demo_%'")
        times = [now - i * 600 for i in range(48, -1, -1)]          # 8 hours, every 10 minutes
        for key in BOARD_OF.values():
            plat = [p for p, k in BOARD_OF.items() if k == key][0]
            for t in times:
                items = []
                for title, where, best, age in CN_TOPICS:
                    if plat in where.split() and t >= now - age * 60:
                        drift = (now - t) / 3600
                        r = best + where.split().index(plat) + drift * rnd.uniform(0.2, 1.2) + rnd.uniform(-0.6, 0.6)
                        items.append((r, VARIANT[plat].format(title)))
                for j, s in enumerate(SOLO.get(plat, [])):
                    items.append((6 + j * 3 + rnd.uniform(-1, 1), s))
                bi = list(BOARD_OF).index(plat)
                for j in range(30):
                    noun = FILL_N[(j * 3 + bi * 5) % len(FILL_N)]
                    items.append((20 + j, noun + FILL_S[(j + bi * 2) % len(FILL_S)]))
                items.sort()
                for rank, (_, title) in enumerate(items[:50], 1):
                    con.execute("INSERT INTO board_items VALUES (?,?,?,?,?,?,?,?)",
                                (key, t, rank, title, title, int(9_000_000 / rank ** 0.8), "https://example.com/", None))
            con.execute("UPDATE boards SET last_ok = ?, last_try = ?, last_n = 50 WHERE board_key = ?", (now, now, key))
        g_keys = set(TRENDS) | {"demo_media_a", "demo_media_b", "demo_media_c"}
        for key in g_keys:
            for t in times[-12:]:
                items = []
                for title, zh, where, best in GLOBAL:
                    if key in where.split():
                        items.append((best + rnd.uniform(-0.4, 0.4), title, zh))
                for j, s in enumerate(TRENDS.get(key, [])):
                    items.append((3 + j, s, None))
                if key.startswith("demo_media"):
                    mi = "abc".index(key[-1])
                    for j in range(8):
                        en, zh = FILL_EN[(j * 3 + mi * 8) % len(FILL_EN)]
                        items.append((6 + j, en, zh))
                items.sort()
                for rank, (_, title, zh) in enumerate(items, 1):
                    con.execute("INSERT INTO board_items VALUES (?,?,?,?,?,?,?,?)",
                                (key, t, rank, title.lower() if key.startswith(("gt_", "x_")) else title, title,
                                 None if key.startswith("demo_media") else int(500_000 / rank),
                                 "https://example.com/", None))
                    if zh:
                        con.execute("INSERT OR REPLACE INTO translations VALUES (?,?,?,?)", (title, "zh", zh, now))
            con.execute("UPDATE boards SET last_ok = ?, last_try = ?, last_n = 20 WHERE board_key = ?", (now, now, key))
        for key in ("bili_popular", "bili_rank_all", "bili_rank_rookie", "bili_rank_36", "bili_rank_188"):
            for t in times[-6:]:
                vids = VIDEOS[:] if key != "bili_rank_rookie" else VIDEOS[4:]
                for rank, (title, up, zone, plays) in enumerate(vids, 1):
                    i = VIDEOS.index((title, up, zone, plays))
                    grown = int(plays * (1 - (now - t) / 86400))
                    v = {"aid": 900000 + i, "bvid": f"BVdemo{i:04d}", "title": title, "pic": cover(i, title),
                         "owner": {"mid": 500000 + i, "name": up}, "tname": zone, "pubdate": now - (i + 3) * 3600 * 5,
                         "duration": 120 + i * 17,
                         "stat": {"view": grown, "like": grown // 12, "favorite": grown // 30, "reply": grown // 400,
                                  "share": grown // 200, "coin": grown // 50, "danmaku": grown // 150}}
                    it = store.put_bili_video(con, v, t, key)
                    it["url"] = "https://www.bilibili.com/"
                    con.execute("INSERT INTO board_items VALUES (?,?,?,?,?,?,?,?)",
                                (key, t, rank, it["item_key"], it["title"], it["heat"], it["url"],
                                 json.dumps(it["extra"], ensure_ascii=False)))
            con.execute("UPDATE boards SET last_ok = ?, last_try = ?, last_n = ? WHERE board_key = ?", (now, now, 12, key))
        for key in ("douyin_music", "qq_up", "qq_new", "kugou_up", "qq_hot", "kugou_top"):
            order = SONGS[:]
            rnd.shuffle(order)
            if key in ("douyin_music", "qq_up", "kugou_up"):
                order.remove(SONGS[0]); order.remove(SONGS[1]); order = SONGS[:2] + order   # noqa: E702
            for t in times[-6:]:
                for rank, s in enumerate(order, 1):
                    con.execute("INSERT INTO board_items VALUES (?,?,?,?,?,?,?,?)",
                                (key, t, rank, s, s, int(3_000_000 / rank), "https://example.com/", None))
            con.execute("UPDATE boards SET last_ok = ?, last_try = ?, last_n = ? WHERE board_key = ?", (now, now, len(order), key))
        con.execute("UPDATE boards SET last_ok = NULL WHERE last_ok IS NULL")
    store.set_meta(con, "heartbeat", int(time.time()))
    store.set_meta(con, "demo", 1)
    brief.save(con, cfg, DEMO_BRIEF, "demo (no model used)")
    con.close()
    return cfg.db_path


def keys_used():
    return set(BOARD_OF.values()) | set(TRENDS) | {s.key for s in sources.all_sources() if s.kind in ("video", "music")}
