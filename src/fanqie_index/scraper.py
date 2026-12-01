# -*- coding: utf-8 -*-
"""小说榜单采集器：HTTP 请求 + __INITIAL_STATE__ 解析 + SQLite 落库。

当前内置平台：fanqie（番茄小说公开排行榜页面），后续在 Phase 3 拆分为多平台插件适配器。

使用：
  fanqie-radar-scrape                        # 默认采集男/女频新书榜并写入 SQLite
  fanqie-radar-scrape --gender female        # 只采女频新书榜
  fanqie-radar-scrape --date 2026-11-29      # 指定快照日期标签（或 11月29日）
  fanqie-radar-scrape --migrate-only         # 仅将 ./data/*.json 导入 SQLite
"""
from __future__ import annotations

import argparse
import contextlib
import json
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from . import storage as ST

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# ── 番茄字体加密解码 ──────────────────────────────────────────────
_START_CODE = 58344
_CHAR_SEQUENCE = [
    "D", "在", "主", "特", "家", "军", "然", "表", "场", "4", "要", "只", "v", "和", "�", "6", "别", "还", "g", "现", "儿", "岁", "�", "�", "此", "象", "月", "3", "出", "战", "工", "相", "o", "男", "直", "失", "世", "F", "都", "平", "文", "什", "V", "O", "将", "真", "T", "那", "当", "�", "会", "立", "些", "u", "是", "十", "张", "学", "气", "大", "爱", "两", "命", "全", "后", "东", "性", "通", "被", "1", "它", "乐", "接", "而", "感", "车", "山", "公", "了", "常", "以", "何", "可", "话", "先", "p", "i", "叫", "轻", "M", "士", "w", "着", "变", "尔", "快", "l", "个", "说", "少", "色", "里", "安", "花", "远", "7", "难", "师", "放", "t", "报", "认", "面", "道", "S", "�", "克", "地", "度", "I", "好", "机", "U", "民", "写", "把", "万", "同", "水", "新", "没", "书", "电", "吃", "像", "斯", "5", "为", "y", "白", "几", "日", "教", "看", "但", "第", "加", "候", "作", "上", "拉", "住", "有", "法", "r", "事", "应", "位", "利", "你", "声", "身", "国", "问", "马", "女", "他", "Y", "比", "父", "x", "A", "H", "N", "s", "X", "边", "美", "对", "所", "金", "活", "回", "意", "到", "z", "从", "j", "知", "又", "内", "因", "点", "Q", "三", "定", "8", "R", "b", "正", "或", "夫", "向", "德", "听", "更", "�", "得", "告", "并", "本", "q", "过", "记", "L", "让", "打", "f", "人", "就", "者", "去", "原", "满", "体", "做", "经", "K", "走", "如", "孩", "c", "G", "给", "使", "物", "�", "最", "笑", "部", "�", "员", "等", "受", "k", "行", "一", "条", "果", "动", "光", "门", "头", "见", "往", "自", "解", "成", "处", "天", "能", "于", "名", "其", "发", "总", "母", "的", "死", "手", "入", "路", "进", "心", "来", "h", "时", "力", "多", "开", "已", "许", "d", "至", "由", "很", "界", "n", "小", "与", "Z", "想", "代", "么", "分", "生", "口", "再", "妈", "望", "次", "西", "风", "种", "带", "J", "�", "实", "情", "才", "这", "�", "E", "我", "神", "格", "长", "觉", "间", "年", "眼", "无", "不", "亲", "关", "结", "0", "友", "信", "下", "却", "重", "己", "老", "2", "音", "字", "m", "呢", "明", "之", "前", "高", "P", "B", "目", "太", "e", "9", "起", "稜", "她", "也", "W", "用", "方", "子", "英", "每", "理", "便", "四", "数", "期", "中", "C", "外", "样", "a", "海", "们", "任",
]


def decode_text(text: str) -> str:
    if not text:
        return ""
    result = []
    for char in text:
        code = ord(char)
        idx = code - _START_CODE
        if 0 <= idx < len(_CHAR_SEQUENCE):
            result.append(_CHAR_SEQUENCE[idx])
        else:
            result.append(char)
    return "".join(result)


# ── 排行榜配置 ────────────────────────────────────────────────────
RANK_CONFIGS = [
    {"gender": 1, "channel": "male",   "type": 1, "rank": "new",  "name": "男频新书榜", "prefix": "male_new",   "entry_cat": "1141"},
    {"gender": 0, "channel": "female", "type": 1, "rank": "new",  "name": "女频新书榜", "prefix": "female_new", "entry_cat": "1139"},
    {"gender": 1, "channel": "male",   "type": 2, "rank": "read", "name": "男频阅读榜", "prefix": "male_read",  "entry_cat": "1141"},
    {"gender": 0, "channel": "female", "type": 2, "rank": "read", "name": "女频阅读榜", "prefix": "female_read","entry_cat": "1139"},
]

_URL_ID = re.compile(r"/page/(\d+)")
_OUTPUT_DIR = Path.cwd() / "data"

_USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:126.0) Gecko/20100101 Firefox/126.0",
]

_STATE_RE = re.compile(r"window\.__INITIAL_STATE__\s*=\s*(\{.*?\})\s*;?\s*</script>", re.DOTALL)


def _extract_bookid(url: str) -> str:
    m = _URL_ID.search(url or "")
    return m.group(1) if m else ""


def _ts() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _wait_step(sleep_sec: float, stop_event: threading.Event | None) -> bool:
    """等待 sleep_sec 秒；若中途触发 stop_event 返回 True 表示应中止。"""
    if sleep_sec <= 0:
        return bool(stop_event and stop_event.is_set())
    if stop_event is None:
        time.sleep(sleep_sec)
        return False
    return stop_event.wait(sleep_sec)


def _fetch(url: str, timeout: int = 15) -> str:
    """HTTP GET，返回 HTML 文本。"""
    req = urllib.request.Request(url, headers={
        "User-Agent": random.choice(_USER_AGENTS),
        "Referer": "https://fanqienovel.com/",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _parse_state(html: str) -> dict:
    """从 HTML 中提取 window.__INITIAL_STATE__ JSON。"""
    m = _STATE_RE.search(html)
    if not m:
        m2 = re.search(r"window\.__INITIAL_STATE__\s*=\s*(\{.*?\})\s*;", html, re.DOTALL)
        if not m2:
            return {}
        try:
            return json.loads(m2.group(1))
        except Exception:
            return {}
    try:
        return json.loads(m.group(1))
    except Exception:
        return {}


def _extract_categories(state: dict) -> list[dict]:
    """从 __INITIAL_STATE__ 中提取分类列表。"""
    cats = []
    try:
        rank = state.get("rank", {})
        cat_list = rank.get("category_list") or rank.get("categoryList") or []
        for c in cat_list:
            cid = str(c.get("category_id") or c.get("categoryId") or "")
            cname = c.get("category_name") or c.get("categoryName") or ""
            if cname and cid:
                cats.append({"name": cname, "id": cid})
    except Exception:
        pass

    if not cats:
        try:
            for val in state.values():
                if isinstance(val, dict):
                    for v2 in val.values():
                        if isinstance(v2, list):
                            for item in v2:
                                if isinstance(item, dict):
                                    cid = str(item.get("category_id") or item.get("categoryId") or "")
                                    cname = item.get("category_name") or item.get("categoryName") or ""
                                    if cname and cid and cname not in [c["name"] for c in cats]:
                                        cats.append({"name": cname, "id": cid})
        except Exception:
            pass
    return cats


def _extract_books(state: dict) -> list[dict]:
    """从 __INITIAL_STATE__ 中提取书目列表。"""
    books = []
    try:
        rank = state.get("rank", {})
        book_list = rank.get("book_list") or rank.get("bookList") or []
        books.extend(book_list)
    except Exception:
        pass

    if not books:
        try:
            for val in state.values():
                if isinstance(val, dict):
                    for v2 in val.values():
                        if isinstance(v2, list):
                            for item in v2:
                                if isinstance(item, dict) and ("book_name" in item or "bookName" in item):
                                    books.append(item)
        except Exception:
            pass
    return books


def _normalize_book(b: dict, category: str = "", rank_pos: int = 0) -> dict:
    """从 __INITIAL_STATE__ 的原始书目数据归一化为标准字典。"""
    def get(*keys):
        for k in keys:
            if k in b and b[k] not in (None, ""):
                return b[k]
        return ""

    title = decode_text(str(get("book_name", "bookName", "title")))
    author = decode_text(str(get("author", "author_name", "authorName")))
    author_id = str(get("author_id", "authorId", "user_id", "userId", "uid"))
    raw_reads = str(get("reading_count", "readingCount", "reads", "read_count", "readCount"))
    reads = decode_text(raw_reads)
    intro = decode_text(str(get("abstract", "intro", "description", "brief")))
    cover = str(get("thumbUri", "thumb_uri", "cover_url", "coverUrl", "cover"))
    bid = str(get("book_id", "bookId"))
    url = str(get("url", "page_url", "pageUrl"))
    if not url and bid:
        url = f"https://fanqienovel.com/page/{bid}"
    if not bid:
        bid = _extract_bookid(url)
    pos = int(get("currentPos") or 0) or int(rank_pos or 0)

    cs = str(get("creationStatus", "creation_status"))
    status = "完结" if cs == "0" else "连载中" if cs == "1" else ""

    raw_score = get("score", "book_score", "rank_score", "rating")
    rating = None
    if raw_score != "":
        score_txt = decode_text(str(raw_score))
        m_score = re.search(r"(\d+(?:\.\d+)?)", score_txt)
        if m_score:
            rating = float(m_score.group(1))

    raw_tags = get("tags", "tag", "category_tags", "categoryTags")
    tags = []
    if isinstance(raw_tags, list):
        tags = [decode_text(str(t)).strip() for t in raw_tags if str(t).strip()]
    elif isinstance(raw_tags, str) and raw_tags.strip():
        tags = [decode_text(x).strip() for x in re.split(r"[,，|/+]+", raw_tags) if x.strip()]

    # 榜单页 categoryV2：MainCategory=主分类，其余为原生标签
    raw_cats = get("categoryV2", "category_v2")
    cat_list = []
    if isinstance(raw_cats, str) and raw_cats.strip():
        try:
            parsed = json.loads(decode_text(raw_cats))
            if isinstance(parsed, list):
                cat_list = [c for c in parsed if isinstance(c, dict)]
        except json.JSONDecodeError:
            cat_list = []
    elif isinstance(raw_cats, list):
        cat_list = [c for c in raw_cats if isinstance(c, dict)]
    main_cat = next((c for c in cat_list if c.get("MainCategory")), None)
    if not category and main_cat:
        category = decode_text(str(main_cat.get("Name") or ""))
    for c in cat_list:
        name = decode_text(str(c.get("Name") or "")).strip()
        if name and name != category and name not in tags:
            tags.append(name)

    chapters = int(get("chapters", "chapter_count", "chapterCount") or 0) or 0
    word_count = int(get("wordNumber", "word_count", "wordCount") or 0) or 0

    return {
        "title": title,
        "author": author,
        "author_id": author_id,
        "reads": reads,
        "rating": rating,
        "tags": tags,
        "intro": intro.replace("\n", " "),
        "cover": cover,
        "url": url,
        "bookid": bid,
        "book_id": bid,
        "status": status,
        "chapters": chapters,
        "word_count": word_count,
        "category": category,
        "rank_pos": pos,
    }


def fetch_rank_categories(
    rank_config: dict,
    limit: int = 30,
    sleep_sec: float = 1.0,
    stop_event: threading.Event | None = None,
    on_log=None,
) -> dict:
    """抓取单个番茄榜单的全部分类（不落库），返回 {"categories": [...], "books": [...]}。"""
    def log(msg: str) -> None:
        if on_log:
            on_log(msg)
        else:
            print(msg)

    if stop_event and stop_event.is_set():
        return {"categories": [], "books": []}

    gender = rank_config["gender"]
    rank_type_num = rank_config["type"]
    rank_name = rank_config["name"]
    entry_cat = rank_config.get("entry_cat", "1139")

    init_url = f"https://fanqienovel.com/rank/{gender}_{rank_type_num}_{entry_cat}"
    log(f"[{_ts()}] 开始 {rank_name}")

    html = ""
    for attempt in range(1, 4):
        if stop_event and stop_event.is_set():
            return {"categories": [], "books": []}
        try:
            html = _fetch(init_url)
            break
        except Exception as e:
            if attempt < 3:
                log(f"  访问失败（第{attempt}次），重试...")
                if _wait_step(2.0, stop_event):
                    return {"categories": [], "books": []}
            else:
                log(f"  ✗ {rank_name} 访问失败: {e}")
                return {"categories": [], "books": []}

    if not html:
        log(f"  ✗ {rank_name} 页面为空")
        return {"categories": [], "books": []}

    state = _parse_state(html)
    if not state:
        log(f"  ✗ {rank_name} 无法解析 __INITIAL_STATE__")
        return {"categories": [], "books": []}

    categories = _extract_categories(state)
    if not categories:
        cat_links = re.findall(
            rf'href="(/rank/{gender}_{rank_type_num}_(\d+))"[^>]*>([^<]+)</a>',
            html,
        )
        for _href, cid, name in cat_links:
            name = name.strip()
            if name and name not in [c["name"] for c in categories]:
                categories.append({"name": name, "id": cid})

    log(f"  {rank_name}: {len(categories)} 个分类")
    init_books = _extract_books(state)

    all_categories: list[dict] = []
    flat_books: list[dict] = []
    decode_warned = False

    def collect_cat(cat_name: str, raw_list: list[dict]) -> None:
        nonlocal decode_warned
        books: list[dict] = []
        for idx, b in enumerate(raw_list[:limit], 1):
            nb = _normalize_book(b, cat_name, rank_pos=idx)
            if not decode_warned and "�" in (nb["title"] + nb["reads"] + nb["author"]):
                decode_warned = True
                log("  ⚠ 检测到番茄字体解密占位符(\uFFFD)，部分字符可能需要更新字体码表")
            books.append(nb)
            flat_books.append(nb)
        all_categories.append({"name": cat_name, "books": books})
        log(f"  {cat_name}: {len(books)} 本")

    if init_books and not categories:
        collect_cat("全部", init_books)
    elif init_books and categories:
        first_cat = categories[0]
        log(f"[{_ts()}] {rank_name} (1/{len(categories)}) {first_cat['name']}")
        collect_cat(first_cat["name"], init_books)

        for ci, cat in enumerate(categories[1:], 2):
            if stop_event and stop_event.is_set():
                log("  ⏹ 收到停止指令，保存已采集部分...")
                break
            cat_name = cat["name"]
            cat_id = cat["id"]
            log(f"[{_ts()}] {rank_name} ({ci}/{len(categories)}) {cat_name}")

            cat_url = f"https://fanqienovel.com/rank/{gender}_{rank_type_num}_{cat_id}"
            cat_html = ""
            for cat_attempt in range(3):
                if stop_event and stop_event.is_set():
                    break
                try:
                    cat_html = _fetch(cat_url)
                    break
                except Exception:
                    if cat_attempt < 2:
                        if _wait_step(2.0, stop_event):
                            break
                    else:
                        log(f"  跳过 {cat_name}")

            if not cat_html:
                continue

            cat_state = _parse_state(cat_html)
            cat_books_raw = _extract_books(cat_state)
            if cat_books_raw:
                collect_cat(cat_name, cat_books_raw)
            if _wait_step(sleep_sec, stop_event):
                log("  ⏹ 收到停止指令，保存已采集部分...")
                break
    else:
        log(f"  ✗ {rank_name} 未找到书籍数据")
        return {"categories": [], "books": []}

    return {"categories": all_categories, "books": flat_books}


def _scrape_rank_type(
    rank_config: dict,
    limit: int = 30,
    sleep_sec: float = 1.0,
    target_date: str = "",
    db_path: str | Path | None = None,
    data_dir: str | Path | None = None,
    save_json: bool = False,
    stop_event: threading.Event | None = None,
    on_log=None,
    platform: str = "fanqie",
) -> int:
    """采集单个番茄榜单并写入 SQLite，返回写入条数。"""
    def log(msg: str) -> None:
        if on_log:
            on_log(msg)
        else:
            print(msg)

    rank_slug = rank_config["rank"]
    rank_name = rank_config["name"]
    prefix = rank_config["prefix"]
    norm_date = ST.normalize_date(target_date) or datetime.now().date().isoformat()
    date_compact = norm_date.replace("-", "")

    res = fetch_rank_categories(
        rank_config, limit=limit, sleep_sec=sleep_sec,
        stop_event=stop_event, on_log=on_log,
    )
    all_categories, flat_books = res["categories"], res["books"]
    if not flat_books:
        return 0

    with contextlib.closing(ST.connect(db_path=db_path, data_dir=data_dir)) as conn:
        saved = ST.upsert_rank_snapshot(
            conn,
            platform=platform,
            channel=rank_config["channel"],
            rank_type=rank_slug,
            rank_date=norm_date,
            books=flat_books,
        )

    if save_json:
        out_dir = Path(data_dir) if data_dir else _OUTPUT_DIR
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / f"fanqie_{prefix}_ranks_{date_compact}.json"
        snapshot = {"date": date_compact, "rank_type": rank_name, "categories": all_categories}
        out_file.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")

    log(f"  ✓ {rank_name} 入库完成：{len(all_categories)} 分类，去重后 {saved} 本")
    return saved


def _run_adapter_platform(
    platform: str,
    limit: int,
    sleep_sec: float,
    gender_filter: str,
    rank_filter: str,
    target_date: str,
    db_path,
    data_dir,
    stop_event,
    on_log,
) -> int:
    """通过平台适配器抓取榜单并写入 SQLite，返回写入条数。"""
    from .platforms import get_adapter

    def log(msg: str) -> None:
        if on_log:
            on_log(msg)
        else:
            print(msg)

    adapter = get_adapter(platform)
    norm_date = ST.normalize_date(target_date) or datetime.now().date().isoformat()

    if rank_filter in ("", "new", "新书榜", "新书"):
        want = "new"
    elif rank_filter in ("read", "阅读榜", "阅读", "hot", "大热榜"):
        want = "hot"
    else:
        want = rank_filter

    specs = list(adapter.rank_specs) if want == "all" else [s for s in adapter.rank_specs if s.rank == want]
    if adapter.name == "fanqie" and want == "hot":
        specs = [s for s in adapter.rank_specs if s.rank == "read"]
    if gender_filter:
        ch = "female" if gender_filter in ("female", "女频", "女") else "male"
        specs = [s for s in specs if s.channel == ch]

    log(f"✓ {adapter.label} · 目标日期 {norm_date} · 共 {len(specs)} 个榜单")
    total = 0
    for spec in specs:
        if stop_event and stop_event.is_set():
            log("⏹ 采集已手动停止")
            break
        books = adapter.fetch_rank_books(
            spec.channel, spec.rank, limit=limit,
            stop_event=stop_event, on_log=on_log,
        )
        if not books:
            continue
        rank_slug = spec.rank
        with contextlib.closing(ST.connect(db_path=db_path, data_dir=data_dir)) as conn:
            saved = ST.upsert_rank_snapshot(
                conn,
                platform=adapter.name,
                channel=spec.channel,
                rank_type=rank_slug,
                rank_date=norm_date,
                books=books,
            )
        total += saved
        log(f"  ✓ {adapter.label} {spec.label} 入库 {saved} 本")

    return total


def run_scraper(
    limit: int = 30,
    sleep_sec: float = 1.0,
    gender_filter: str = "",
    rank_filter: str = "new",
    target_date: str = "",
    db_path: str | Path | None = None,
    data_dir: str | Path | None = None,
    save_json: bool = False,
    stop_event: threading.Event | None = None,
    on_log=None,
    platform: str = "fanqie",
) -> bool:
    """抓取榜单并写入 SQLite。默认仅抓新书榜，默认平台番茄。"""
    def log(msg: str) -> None:
        if on_log:
            on_log(msg)
        else:
            print(msg)

    norm_date = ST.normalize_date(target_date) or datetime.now().date().isoformat()
    target_db = ST.resolve_db_path(db_path=db_path, data_dir=data_dir)
    platforms = ["fanqie", "qimao"] if platform == "all" else [platform or "fanqie"]
    log(f"✓ 采集就绪 · 平台 {'/'.join(platforms)} · 目标日期 {norm_date}")
    log(f"数据库：{target_db}")
    log("-" * 40)

    total_saved = 0

    # 番茄沿用既有分类抓取
    if "fanqie" in platforms:
        configs = list(RANK_CONFIGS)
        if gender_filter:
            g = 0 if gender_filter in ("female", "女频", "女") else 1
            configs = [c for c in configs if c["gender"] == g]
        if rank_filter and rank_filter != "all":
            r = 1 if rank_filter in ("new", "新书榜", "新书") else 2
            configs = [c for c in configs if c["type"] == r]

        for rc in configs:
            if stop_event and stop_event.is_set():
                log("⏹ 采集已手动停止")
                return False
            total_saved += _scrape_rank_type(
                rc,
                limit=limit,
                sleep_sec=sleep_sec,
                target_date=norm_date,
                db_path=db_path,
                data_dir=data_dir,
                save_json=save_json,
                stop_event=stop_event,
                on_log=on_log,
            )

    # 其他平台走适配器
    for plat in platforms:
        if plat == "fanqie":
            continue
        if stop_event and stop_event.is_set():
            break
        try:
            total_saved += _run_adapter_platform(
                plat, limit=limit, sleep_sec=sleep_sec,
                gender_filter=gender_filter, rank_filter=rank_filter,
                target_date=norm_date, db_path=db_path, data_dir=data_dir,
                stop_event=stop_event, on_log=on_log,
            )
        except Exception as e:
            log(f"  ✗ 平台 {plat} 采集失败：{type(e).__name__} {e}")

    if stop_event and stop_event.is_set():
        log(f"⏹ 已停止，已写入 {total_saved} 条记录")
        return False

    log(f"✓ 全部采集完成！共写入 {total_saved} 条，刷新看板即可查看")
    return True


def main() -> None:
    ap = argparse.ArgumentParser(description="小说新书榜采集器（HTTP + SQLite，多平台）")
    ap.add_argument("--platform", choices=["fanqie", "qimao", "all"], default="fanqie", help="平台（默认 fanqie；all=番茄+七猫）")
    ap.add_argument("--gender", choices=["female", "male", "女频", "男频", "女", "男", ""], default="", help="只抓指定频道（默认男女频全抓）")
    ap.add_argument("--rank", choices=["new", "read", "hot", "all", "新书榜", "阅读榜", "大热榜"], default="new", help="榜单类型（默认仅抓新书榜 new；阅读/大热用 read/hot）")
    ap.add_argument("--date", default="", help="指定记录日期（如 2026-11-29 或 11月29日，默认今天）")
    ap.add_argument("--limit", type=int, default=30, help="每个分类（或每榜）抓取上限（默认 30）")
    ap.add_argument("--sleep", type=float, default=1.0, help="请求间隔秒数（默认 1）")
    ap.add_argument("--data", default="", help="数据目录（默认 ./data）")
    ap.add_argument("--db", default="", help="SQLite 数据库路径（默认 <data>/novel_radar.db）")
    ap.add_argument("--save-json", action="store_true", help="番茄采集时同时备份原始 JSON 快照")
    ap.add_argument("--migrate-only", action="store_true", help="仅将已有 JSON 快照导入 SQLite，不发起网络采集")
    a = ap.parse_args()

    global _OUTPUT_DIR
    data_dir = Path(a.data) if a.data else Path.cwd() / "data"
    _OUTPUT_DIR = data_dir
    db_path = Path(a.db) if a.db else None

    if a.migrate_only:
        with contextlib.closing(ST.connect(db_path=db_path, data_dir=data_dir)) as conn:
            res = ST.migrate_json_dir(conn, data_dir)
            print(f"✓ 迁移完成：导入 {res['files']} 个快照文件，共 {res['rows']} 条榜单记录")
        return

    run_scraper(
        limit=a.limit,
        sleep_sec=a.sleep,
        gender_filter=a.gender,
        rank_filter=a.rank,
        target_date=a.date,
        db_path=db_path,
        data_dir=data_dir,
        save_json=a.save_json,
        platform=a.platform,
    )


if __name__ == "__main__":
    main()
