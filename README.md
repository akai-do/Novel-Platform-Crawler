# 新书雷达 Novel Radar（Phase 3）

> 多平台新书榜采集 · 详情/作者补全 · 成名作家过滤 · SQLite 历史库 · 单日/区间日增量看板
> 纯 Python 标准库（sqlite3 + urllib + http.server），零第三方运行时依赖。

Phase 1：瘦身 + SQLite 历史底座 + 日期/区间增量 + 看板
Phase 2：番茄详情补全 + 作者主页核验 + 老书在读探测
Phase 3：平台适配器与**七猫免费小说**接入（含公开评分），多平台统一口径

---

## 一、已完成能力

| 能力 | 平台 | 状态 |
|---|---|---|
| 新书榜采集（男/女频） | 番茄、七猫 | ✅ |
| 大热榜 / 阅读榜采集 | 番茄（阅读榜）、七猫（大热榜） | ✅ |
| 详情补全：标签、字数、累计阅读、简介、状态 | 番茄、七猫 | ✅ |
| **评分** | 七猫（公开 9.x 分） | ✅ |
| 评分 | 番茄 | ⚠ 网页端不公开，保留字段为空 |
| 作者主页核验：作品数、徽章、粉丝/创作天数 | 番茄、七猫 | ✅ |
| 老书在读探测（作者其他作品累计阅读） | 番茄、七猫 | ✅ |
| 成名作家过滤（签约大神 / 作品数 > N / 万读老书） | 全平台 | ✅ |
| 单日 / 日期区间查询，精确日增量与跨天日均 | 全平台 | ✅ |
| 看板：平台切换、日期、区间、筛选、排序、CSV | 全平台 | ✅ |
| 采集 / 补全进度与停止 | 全平台 | ✅ |

### 指标口径（重要）

| 平台 | 榜单指标 | 详情补充 | 评分 |
|---|---|---|---|
| 番茄 | 在读人数 | 字数、累计阅读、标签、简介 | 无（网页端不公开） |
| 七猫 | **热度** | 字数、累计阅读、累计人气、标签、简介 | **有（9.x 分）** |

看板会按平台自动切换「在读 / 热度」文案；跨平台对比时请注意指标口径不同。

---

## 二、快速开始

```bash
cd fanqie-radar
set PYTHONPATH=src          # PowerShell: $env:PYTHONPATH="src"
python -m fanqie_index.web --data data --port 8401
```

浏览器打开 <http://127.0.0.1:8401>，或双击 `启动看板.bat`。

### 采集

```bash
# 番茄新书榜（默认）
python -m fanqie_index.scraper --data data

# 七猫新书榜（男/女频）
python -m fanqie_index.scraper --platform qimao --data data

# 一次采两个平台
python -m fanqie_index.scraper --platform all --data data

# 指定记录日期 / 只抓女频 / 七猫大热榜
python -m fanqie_index.scraper --platform qimao --gender female --rank hot --date 2026-12-01

# 只把旧 JSON 快照导入 SQLite（不联网）
python -m fanqie_index.scraper --migrate-only --data data
```

### 补全详情与作者

```bash
# 番茄：前 60 本详情 + 作者核验
python -m fanqie_index.enrich --data data --max-books 60

# 七猫：含评分、标签、作者作品数
python -m fanqie_index.enrich --platform qimao --data data --max-books 60

# 两个平台依次补全
python -m fanqie_index.enrich --platform all --data data --max-books 40
```

看板「🔍 扫榜」弹窗里可选平台、频道、榜单与记录日期；底部「🧩 补全详情 / 作者」同样可选平台，带进度、日志与停止。

> 平台限制：新书榜网页端只返回**当下最新**数据，无法回溯任意历史日。「记录日期」用于给本次采集
> 打日期标签（默认今天），历史分析依赖每天持续入库。

---

## 三、成名作家过滤规则

默认阈值可在顶栏「作品≤N本」调整，API 参数 `max_works` / `min_old_reads` 可配置。

| 命中条件 | 番茄 | 七猫 |
|---|---|---|
| 官方徽章/简介含 `大神 / 金番 / 白金 / 殿堂 / 至尊 / 名家 / 超人气` | 作者页 `.mark` | `author_level=888` 或简介关键词 |
| 历史作品数 `> N`（默认 N=2） | 作者页「全部作品（N）」 | 作者页「作品总数」 |
| 老书最大累计阅读 `≥ 10000` | 作品列表 → 详情 readCount | 作品列表 → 详情「次阅读」 |
| 普通签约作者但作品 ≤ N、无万读老书 | 保留 | 保留 |
| 尚未核验 | 保留（不误杀） | 保留（不误杀） |

「老书」= 作者主页作品列表中排除本次榜单书目后的其余作品；最多探测 `--max-old-probes` 本（默认 5），
命中阈值即提前停止。详情缓存 3 天、作者缓存 14 天，可调或 `--force` 强制刷新。

---

## 四、日增量口径

| 场景 | 返回 |
|---|---|
| 目标日是库中第一天（无更早快照） | `daily_reads_delta=null`，前端显示「首日基线」 |
| 与上一份快照相隔 1 天 | `daily_reads_delta = 指标差`，`is_exact_daily=true` |
| 相隔 D>1 天 | `daily_reads_delta = round(指标差 / D)`，`delta_days=D` |
| 区间查询（首末日都在区间内） | `reads_delta = 末日 - 首日`，日均按实际天数折算；附 `days_on_rank`、`best_pos` |
| 区间内只出现 1 天 | 自动取区间前最近快照作为基线计算增量 |

---

## 五、HTTP API

所有查询都接受 `platform=fanqie|qimao`（空或 `all` = 全部平台）。

| 端点 | 主要参数 | 作用 |
|---|---|---|
| `/api/platforms` | — | 已注册平台、指标名与榜单列表 |
| `/api/meta` | — | 数据库概览（书目/记录/作者、日期、平台） |
| `/api/dates` | platform, channel, rank | 已入库日期列表 |
| `/api/books` | platform, channel, rank, `date` 或 `start_date`+`end_date`, category, q, tag, status, min_reads, exclude_established, max_works, sort, top | 榜单查询（日增量 + 作者状态 + 标签/字数/评分） |
| `/api/book` | book_id, platform | 单本详情（简介、标签、评分、字数、累计阅读、作者档案、历史） |
| `/api/heat` | 同 books | 品类热度聚合 |
| `/api/trend` | platform, channel, rank, date, top | 与上一份快照对比 |
| `/api/find` | q, limit | 跨平台按书名/作者/简介/标签搜索 |
| `/api/export` | 同 books | 导出 CSV（UTF-8 BOM，含平台/指标类型） |
| `/api/scrape` (POST) | platform, gender, rank, date, limit, sleep | 启动采集 |
| `/api/scrape/status` / `/api/scrape/stop` | — | 进度 / 停止 |
| `/api/enrich` (POST) | platform, date, channel, rank, max_books, refresh_days, force | 启动补全 |
| `/api/enrich/status` / `/api/enrich/stop` | — | 进度 / 停止 |

排序 `sort`：`daily_delta`（默认）｜`reads`｜`rating`｜`pos`｜`follow`。

七猫的「阅读榜」对应大热榜（`rank=hot`）；番茄的阅读榜为 `rank=read`。

---

## 六、代码结构

```
src/fanqie_index/
  storage.py      SQLite 存储：表结构 / JSON 迁移 / 单日与区间增量 / 作者判定 / 详情与历史
  analysis.py     品类热度、趋势差分、CSV 导出
  scraper.py      采集调度：番茄分类抓取 + 适配器平台抓取，多平台写入 SQLite
  enrich.py       补全调度：平台详情/作者抓取、老书在读探测、缓存与 CLI
  web.py          本地看板 HTTP 服务（静态页 + JSON + CSV + 采集/补全控制）
  platforms/
    base.py       适配器协议、HTTP、数字解析
    fanqie.py     番茄适配器（包装既有采集/补全）
    qimao.py      七猫适配器：榜单 API / 详情页 / 作者页
  sample_data/    内置公开榜单快照（零配置兜底）
web/              index.html / app.js / style.css（纯原生，无 CDN）
tests/            storage / enrich / scraper / platforms / web 共 51 项测试
_archive_phase1/  Phase 1 精简下来的旧模块与旧测试（保留回滚，不参与运行）
```

新增平台：实现 `PlatformAdapter`（`fetch_rank_books` / `fetch_book_detail` / `fetch_author_profile`），
在 `platforms/__init__.py` 注册即可，采集、补全、看板与 API 自动生效。

---

## 七、后续路线

- **Phase 4**：每日定时采集 + 自动补全（Windows 计划任务 / 后台调度），任意日期区间都有连续基线。
- **更多平台**：纵横（SSR 榜单可解析，作者主页有「大神训练营导师」标识）、晋江（反爬/TLS 不稳定，
  需重试与分页优化）、起点（风控较强，暂不接入）。接入时按同一适配器协议补充。

---

## 八、开发与测试

```bash
pip install -e ".[dev]"
python -m pytest        # 51 项：迁移/日增量/区间/过滤/详情/作者/七猫解析/平台调度/Web
```

## 免责声明

本项目仅提供数据读取、整理与分析能力。数据采集与使用须遵守目标平台的用户协议与所在地法律法规，
仅供个人学习研究，请勿用于商业转载或批量分发。
