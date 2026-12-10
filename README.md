# 风向台 Fengxiang

**一条命令，把抖音、微博、B站、知乎、快手、百度、头条、腾讯新闻的热榜，B站各区视频榜，抖音 / QQ / 酷狗音乐榜，以及 Google、X、YouTube、维基百科、Hacker News 和十几家海外媒体头条，收进你自己电脑上的一个实时看板；接上大模型，它每天还会替你写一份「现在该做什么内容」的商机简报。**

> One command turns 50+ public trending charts — China's major platforms plus overseas trends and news — into a self-hosted live dashboard. Plug in any LLM (OpenAI, Claude, DeepSeek, Qwen, Ollama…) and it also writes you a daily "what to make next" brief.

在线体验（我们自己部署的版本）：**https://nuomii.top/fengxiang/**

![风向台总览：跨平台热点矩阵](docs/screenshot-overview.jpg)

<sub>截图为内置示例数据（`python -m fengxiang demo`），标题、作品、数字均为虚构。</sub>

| 海外 / Global | B站视频 / Bilibili charts |
| --- | --- |
| ![海外热点](docs/screenshot-global.jpg) | ![B站视频榜](docs/screenshot-video.jpg) |

---

## 能看什么 / What you get

| 模块 | 内容 | 需要什么 |
| --- | --- | --- |
| **跨平台热点矩阵** | 同一件事在 8 个国内平台的名次并排对比，几个平台同时在榜 = 全网级；一小时内新上榜标 NEW；每条 8 小时 / 24 小时名次走势 | 无 |
| **话题热榜** | 抖音、微博、B站、快手、百度、头条、知乎、腾讯新闻，每 10 分钟一期，保存历史 | 无 |
| **B站视频榜** | 综合热门、全站 / 原创 / 新人排行、15 个分区排行；上榜视频掉榜后继续追踪播放和点赞 14 天 | 无 |
| **音乐** | 抖音热歌榜、QQ 音乐飙升 / 热歌 / 新歌、酷狗飙升 / TOP500（网易云 3 个榜可选）；自动找出「多个平台同时在涨的歌」 | 无 |
| **海外** | Google 每日热搜（美 / 英 / 日）、X 趋势（美 / 日）、YouTube 热门音乐、英文维基昨日最热、Hacker News，以及 BBC、纽约时报、半岛、彭博、日经亚洲、NPR、德国之声、法国24、天空新闻、日本时报、CNBC、华盛顿邮报的官方 RSS 头条；跨来源归并成「同一件事」 | 无（国内网络需代理） |
| **关注词** | 你关心的词在所有榜单上高亮，并定时在 B站公开搜索，看最近有谁在做、做得怎样 | 无 |
| **AI 商机简报** | 模型读完线索包后自己挑 4 个方向，程序去抖音 / B站 / 百度 / 知乎搜索联想和 B站搜索里「往下挖一层」，再写成简报：机会、证据、空档、怎么做、时间窗口、风险、把握 | 一个大模型 key（或本地 Ollama） |
| **海外标题中译** | 海外热搜和媒体头条自动翻成中文（只翻一次，缓存） | 同上 |
| **登录态数据（插件）** | 抖音 / 小红书 / B站的关键词搜索结果和评论，导入同一个仓库、进简报 | 你自己用 MediaCrawler 登录采集 |

全部数据存在本地一个 SQLite 文件里，你可以直接用任何工具查。

---

## 三档用法 / Three levels

### 1. 零配置 — 不填任何 key、不登录任何账号

```bash
git clone https://github.com/gujixuan12-rgb/fengxiang.git
cd fengxiang
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m fengxiang collect      # 第一次采集，约 1–2 分钟
python -m fengxiang run          # 常驻：持续采集 + 看板  →  http://127.0.0.1:8765
```

不想等网络？`python -m fengxiang demo` 用内置的虚构数据直接打开看板。

> 在中国大陆：国内平台直连即可，海外来源需要代理——在 `config.yaml` 里填 `network.proxy_overseas: http://127.0.0.1:7890`（换成你自己的代理）。在海外：国内平台一般也能直接访问。

### 2. 接大模型 — 开启 AI 简报和海外标题翻译

```bash
python -m fengxiang init         # 生成 config.yaml 和 .env
```

在 `.env` 里填一个 key，在 `config.yaml` 的 `llm:` 里选提供方：

| 提供方 | `llm.provider` | `llm.base_url` | `llm.model`（示例） | `.env` |
| --- | --- | --- | --- | --- |
| OpenAI | `openai` | 留空 | 留空（默认 `gpt-5-mini`） | `OPENAI_API_KEY=` |
| Claude（Anthropic 原生接口） | `anthropic` | 留空 | 留空（默认 `claude-sonnet-5-5`） | `ANTHROPIC_API_KEY=` |
| DeepSeek | `openai` | `https://api.deepseek.com/v1` | `deepseek-chat` | `FENGXIANG_LLM_API_KEY=` |
| 通义千问 | `openai` | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` | `FENGXIANG_LLM_API_KEY=` |
| OpenRouter / 硅基流动 / Kimi / 智谱… | `openai` | 各家的 OpenAI 兼容地址 | 各家模型名 | `FENGXIANG_LLM_API_KEY=` |
| Ollama / LM Studio（本地，免费） | `openai` | `http://localhost:11434/v1` | `qwen2.5:14b` 等 | 不需要 |

```bash
python -m fengxiang llm-test     # 发一句话试试连通
python -m fengxiang brief        # 马上写一份简报（Markdown + HTML，看板「AI 简报」页可直接看）
```

`run` 运行期间，每天 `brief.schedule`（默认 18:00）自动写一份。在 `brief.persona` 里写清楚「你是谁、能做什么、不做什么」，简报会按这个判断值不值得做。`brief.dig_queries: 0` 只调用一次模型，最省钱。

### 3. 接登录态采集（可选，默认关闭）

抖音搜索、小红书搜索、评论这类数据需要登录。风向台**自己不登录任何平台、不保存任何账号**，而是导入开源爬虫 [MediaCrawler](https://github.com/NanmiCoder/MediaCrawler) 的输出：

1. 按 MediaCrawler 的说明安装，用**你自己的账号**登录。它支持 CDP 模式：先用 `--remote-debugging-port=9222` 启动你平时用的、已经登录好的 Chrome，再在 MediaCrawler 配置里打开 `ENABLE_CDP_MODE`，就能直接用这个浏览器的登录态。
2. MediaCrawler 的 `SAVE_DATA_OPTION` 设成 `json`（或 `jsonl`），照常跑关键词搜索。
3. 在风向台 `config.yaml` 里：

```yaml
plugins:
  mediacrawler:
    enabled: true
    data_dir: ../MediaCrawler/data      # MediaCrawler 的 data 目录
    interval_minutes: 30
    # 可选：每次导入前替你跑一遍搜索（{keyword} 换成 watch.keywords 里的每个词；参数以你的 MediaCrawler 版本为准）
    # run_command: python main.py --platform dy --lt qrcode --type search --keywords {keyword}
    # run_cwd: ../MediaCrawler
```

也可以手动导入一次：`python -m fengxiang import ../MediaCrawler/data`。识别 `抖音 / B站 / 小红书` 的 `*contents*` 和 `*comments*` 文件，重复导入自动去重。导入的作品会出现在 AI 简报的线索里（「点赞涨得最快的作品」）。

请控制搜索频率：平台会对频繁搜索弹验证码、甚至让登录失效，这是你自己账号的风险。

### English quick guide

1. **Zero config.** `pip install -r requirements.txt`, then `python -m fengxiang collect` (first fetch, 1–2 min) and `python -m fengxiang run` (keeps collecting, dashboard on http://127.0.0.1:8765). No keys, no accounts. `python -m fengxiang demo` shows the dashboard with made-up data and no network. In mainland China, set `network.proxy_overseas` for the overseas sources.
2. **Add an LLM.** `python -m fengxiang init` creates `config.yaml` and `.env`. Put a key in `.env` (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or `FENGXIANG_LLM_API_KEY` for any OpenAI-compatible service such as DeepSeek, Qwen, OpenRouter; a local Ollama needs no key). You then get a daily AI opportunity brief (`python -m fengxiang brief`, `brief.language: en` for English) and translated overseas headlines. The model first picks what to dig into, the program runs public search suggestions and Bilibili searches for it, then the model writes the brief.
3. **Login-based data (optional).** Fengxiang never logs in anywhere. Run [MediaCrawler](https://github.com/NanmiCoder/MediaCrawler) with your own account (it can reuse your logged-in Chrome via CDP mode), save as JSON, and point `plugins.mediacrawler.data_dir` at its `data` folder; Douyin / Xiaohongshu / Bilibili search results and comments are imported and deduplicated.

---

## 常用命令 / Commands

| 命令 | 作用 |
| --- | --- |
| `python -m fengxiang init` | 在当前目录生成 `config.yaml` 和 `.env` |
| `python -m fengxiang run` | 常驻运行：采集 + 看板（`--no-web` 只采集） |
| `python -m fengxiang collect` | 马上把所有开启的来源采一遍（`--due` 只采到点的，`--only weibo_hot,hn`） |
| `python -m fengxiang web` | 只开看板 |
| `python -m fengxiang status` | 每个来源的状态、上次成功时间、报错 |
| `python -m fengxiang sources` | 列出全部来源和开关 |
| `python -m fengxiang show weibo_hot` | 在终端看某个榜最新一期 |
| `python -m fengxiang leads` | 打印「线索包」（简报的原料，不需要模型） |
| `python -m fengxiang sug 露营` | 一个词在抖音 / B站 / 百度 / 知乎的搜索联想 |
| `python -m fengxiang search 露营` | B站公开搜索（结果入库） |
| `python -m fengxiang brief` | 写一份 AI 简报 |
| `python -m fengxiang translate` | 翻译海外标题 |
| `python -m fengxiang llm-test` | 测试模型连通 |
| `python -m fengxiang import <dir>` | 导入 MediaCrawler 数据 |
| `python -m fengxiang demo` | 虚构数据演示 |
| `python -m fengxiang service systemd\|windows\|launchd` | 生成后台服务配置 |

`pip install .` 之后也可以直接用 `fengxiang <命令>`。

## 配置 / Configuration

所有项都可省略，缺什么就用默认值；完整说明见 [`config.example.yaml`](config.example.yaml)。密钥放 `.env`（[`.env.example`](.env.example)），不要写进 `config.yaml`。

| 配置 | 默认 | 说明 |
| --- | --- | --- |
| `data_dir` | `./data` | 数据库和简报的位置 |
| `timezone` | 本机时区 | 如 `Asia/Shanghai`，影响显示和简报时间 |
| `retention_days` | `14` | 榜单历史保留天数（全部来源都开时每天约 20–30 MB） |
| `network.proxy` / `proxy_overseas` | 空 | 全部 / 只给海外来源和云端模型用的代理；也认 `HTTPS_PROXY` |
| `sources.groups` | 全部 5 组 | `cn_topic` `cn_video` `cn_music` `global_trends` `global_media` |
| `sources.enable` / `disable` | 空 | 单个来源开关，键名见 `sources` 命令 |
| `sources.intervals` | 见代码 | 单个来源的采集间隔（秒）；`min_interval` 是下限，默认 300 |
| `watch.keywords` | 空 | 关注词：全榜高亮 + 定时 B站搜索 + 简报优先 |
| `llm.*` | OpenAI 兼容 | 见上表 |
| `brief.language` | `zh` | `zh` 或 `en` |
| `brief.schedule` | `18:00` | 每天自动写简报的时间；空 = 只手动 |
| `brief.output_dir` | `<data_dir>/briefs` | 简报输出目录 |
| `web.host` / `web.port` | `127.0.0.1` / `8765` | 看板地址。看板没有登录，改成 `0.0.0.0` 前请想清楚 |
| `plugins.mediacrawler.*` | 关闭 | 见「接登录态采集」 |

环境变量可以覆盖常用项：`FENGXIANG_CONFIG`、`FENGXIANG_DATA_DIR`、`FENGXIANG_PROXY`、`FENGXIANG_PROXY_OVERSEAS`、`FENGXIANG_WEB_HOST`、`FENGXIANG_WEB_PORT`、`FENGXIANG_LLM_PROVIDER`、`FENGXIANG_LLM_BASE_URL`、`FENGXIANG_LLM_MODEL`、`FENGXIANG_LLM_API_KEY`、`FENGXIANG_TIMEZONE`。

## 挂后台 / Run in the background

`run` 是一个普通的前台进程，Ctrl+C 停止。想开机自启：

- **Linux（systemd）**：`python -m fengxiang service systemd > ~/.config/systemd/user/fengxiang.service`，然后 `systemctl --user enable --now fengxiang`。
- **Windows（任务计划）**：`python -m fengxiang service windows` 会打印一条 `schtasks` 命令，在 cmd 里运行即可登录时自启。
- **macOS（launchd）**：`python -m fengxiang service launchd` 打印 plist，按注释放进 `~/Library/LaunchAgents/`。
- **Docker**：`docker compose up -d`，数据在 `./data`；自定义配置把 `config.yaml` 挂到 `/app/config.yaml`（见 `docker-compose.yml`），密钥放 `.env`。

## 架构 / Architecture

```mermaid
flowchart LR
  subgraph Sources["公开来源（免登录）"]
    CN["国内话题榜 ×8<br/>B站视频榜 ×19<br/>音乐榜 ×6(+3)"]
    GL["Google / X / YouTube<br/>维基 / HN<br/>媒体 RSS ×12"]
  end
  MC["MediaCrawler 输出<br/>（可选，你自己登录）"]
  CN & GL -->|collector：按间隔并发抓取<br/>失败自动退避| DB[("SQLite<br/>榜单历史 + 作品快照")]
  MC -->|plugins/mediacrawler| DB
  DB --> AN["analysis：跨平台归并<br/>新上榜 / 黑马 / 跨榜歌曲<br/>关注词命中"]
  AN --> WEB["web：本地看板<br/>127.0.0.1:8765"]
  AN --> LEADS["线索包"]
  LEADS --> LLM{"大模型<br/>OpenAI 兼容 / Anthropic"}
  LLM -->|挑方向| DIG["公开追查：<br/>搜索联想 + B站搜索"]
  DIG --> LLM
  LLM --> BRIEF["AI 商机简报<br/>Markdown + HTML"]
  BRIEF --> WEB
```

```
fengxiang/
  cli.py            命令行
  config.py         默认值 ← config.yaml ← 环境变量
  sources/cn.py     国内榜单、搜索联想、B站搜索
  sources/overseas.py  海外热榜和媒体 RSS
  collector.py      采集循环（并发、退避、掉榜追踪、清理）
  store.py          SQLite 表结构和写入
  analysis.py       跨平台归并、线索包
  brief.py          AI 简报（两步：挑方向 → 追查 → 写）
  llm.py            OpenAI 兼容 + Anthropic 原生接口（只用标准库）
  translate.py      海外标题翻译
  watch.py          关注词
  plugins/mediacrawler.py   登录态数据导入
  web/              看板（标准库 HTTP 服务 + 单页 HTML）
```

依赖只有 `pyyaml` 和 `tzdata`，网络请求全部用 Python 标准库，Python 3.9+，Linux / macOS / Windows 都能跑。测试：`python -m unittest discover -s tests`（离线，不联网）。

## 路线图 / Roadmap

内部版里有、这一版还没放进来的（拆不干净或依赖我们自己的环境）：

- [ ] **预测台账**：把简报里的判断写成可核对的预测，到期自动去平台量结果、算命中率，积累「规律库」反哺下一期。
- [ ] **抖音账号追踪**：定时读一批账号的新作品和互动数据（内部版依赖自己的浏览器脚本）。
- [ ] **小红书频道推荐流**：小红书网页没有热榜，内部版用登录浏览器读各频道推荐流代替。
- [ ] **抖音 / 小红书作品重采**：对已入库作品按「越新、涨得越快采得越勤」重新采互动数。
- [ ] **调查员模式**：让模型自己多轮调用检索工具（含排队的抖音 / 小红书搜索），而不是现在的「一轮挑方向 + 程序追查」。
- [ ] **敏感话题过滤**：可配置词表，把灾难、刑案等话题在看板上调暗。
- [ ] 地球视图、手机端布局、更多海外平台（YouTube 全品类、TikTok 等暂无可靠的免登录公开来源）。

欢迎提 issue 和 PR。

## 合规声明 / Disclaimer

- 本项目**仅供个人学习和研究**。只读取各平台对未登录访客公开的榜单页面 / 接口和官方 RSS，只取标题、名次、链接和公开热度数字，不抓正文、不绕过付费墙或登录。
- 请遵守各平台的服务条款和 robots 规则，**控制采集频率**（默认间隔 10–60 分钟，硬下限 5 分钟），**不要用于大规模抓取，不要转售或公开再分发采集到的数据**，不要用于任何商业数据服务。
- 登录态插件使用你自己的账号、由你自己运行第三方工具，相关风险和责任由使用者自行承担。
- 平台接口随时可能变化，某个来源失效时看板「状态」页会显示错误，其它来源不受影响。
- AI 简报由大模型根据公开数据生成，可能出错，仅供参考，不构成任何建议。

*English: for personal research only. Fengxiang reads public, logged-out charts and official RSS feeds (titles, ranks, links, public heat numbers). Respect each site's terms and robots rules, keep the default polite intervals, and do not use it for large-scale scraping or resale of data. The optional login plugin runs third-party software with your own account at your own risk.*

## 许可 / License

[MIT](LICENSE) © gujixuan12-rgb

## 关于 / About

由 **Tessel Works** 制作。

Made by **Tessel Works**.

- 网站：[nuomii.top](https://nuomii.top)　·　在线版风向台：[nuomii.top/fengxiang](https://nuomii.top/fengxiang/)
- 抖音：「糯米小克」（抖音号 nuomii.top）
