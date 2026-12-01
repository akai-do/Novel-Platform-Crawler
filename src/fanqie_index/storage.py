# -*- coding: utf-8 -*-
"""SQLite 历史存储层：多平台新书榜入库、旧 JSON 快照迁移、日期/区间增量查询与成名作家过滤。

设计原则：
  - 纯 Python 标准库（sqlite3 + json + datetime），零第三方依赖。
  - 主键粒度：
      books       (platform, book_id)
      authors     (platform, author_key)
      daily_ranks (platform, channel, rank_type, rank_date, book_id)
  - 真实日增量：基于前后日期快照严格按天数差计算；首日基线不伪造增量。
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Any

DEFAULT_DB_NAME = "novel_radar.db"
DEFAULT_MAX_AUTHOR_WORKS = 2
DEFAULT_MIN_OLD_READS = 10_000

_URL_ID = re.compile(r"/page/(\d+)")
_JSON_NAME_FWD = re.compile(r"^fanqie_(female|male)_([a-z_]+?)_ranks_(\d{8})\.json$")
_JSON_NAME_REV = re.compile(r"^fanqie_([a-z_]+?)_(female|male)_ranks_(\d{8})\.json$")
_CN_DATE_FULL = re.compile(r"^(\d{4})年(\d{1,2})月(\d{1,2})日?$")
_CN_DATE_SHORT = re.compile(r"^(\d{1,2})月(\d{1,2})日?$")


def parse_reads(s: Any) -> int:
    """阅读数字符串转整数：'24.1万' -> 241000，'1.2亿' -> 120000000，'3000' -> 3000。"""
    if isinstance(s, (int, float)):
        return int(s)
    if not s:
        return 0
    text = str(s).strip()
    m = re.match(r"([\d.]+)\s*(万|亿)?", text)
    if not m:
        return 0
    val = float(m.group(1))
    unit = m.group(2)
    if unit == "万":
        val *= 10_000
    elif unit == "亿":
        val *= 100_000_000
    return int(val)


def normalize_date(raw: Any, default_year: int | None = None) -> str:
    """将常见日期格式统一为 YYYY-MM-DD（空值返回 ''，非法格式抛 ValueError）。

    支持：'2026-11-29'、'2026/11/29'、'20261129'、'2026年11月29日'、'11月29日'、'11-29'。
    """
    if raw is None:
        return ""
    if isinstance(raw, datetime):
        return raw.date().isoformat()
    if isinstance(raw, date):
        return raw.isoformat()
    s = str(raw).strip()
    if not s:
        return ""
    year_fallback = default_year or date.today().year

    if re.fullmatch(r"\d{8}", s):
        return datetime.strptime(s, "%Y%m%d").date().isoformat()
    if re.fullmatch(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", s):
        parts = re.split(r"[-/]", s)
        return date(int(parts[0]), int(parts[1]), int(parts[2])).isoformat()
    m = _CN_DATE_FULL.match(s)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
    m = _CN_DATE_SHORT.match(s)
    if m:
        return date(year_fallback, int(m.group(1)), int(m.group(2))).isoformat()
    if re.fullmatch(r"\d{1,2}[-/]\d{1,2}", s):
        parts = re.split(r"[-/]", s)
        return date(year_fallback, int(parts[0]), int(parts[1])).isoformat()
    raise ValueError(f"无法解析日期格式: {raw!r}")


def _extract_bookid(url: str) -> str:
    m = _URL_ID.search(url or "")
    return m.group(1) if m else ""


def _parse_tags(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
        except json.JSONDecodeError:
            pass
        return [x.strip() for x in re.split(r"[,，|/+]+", raw) if x.strip()]
    return []


def default_data_dir() -> Path:
    env_dirs = os.environ.get("FANQIE_INDEX_DATA_DIRS") or os.environ.get("NOVEL_RADAR_DATA_DIR")
    if env_dirs:
        first = env_dirs.split(os.pathsep)[0].strip()
        if first:
            return Path(first)
    single = os.environ.get("FANQIE_INDEX_DATA_DIR")
    if single:
        return Path(single)
    return Path.cwd() / "data"


def resolve_db_path(db_path: str | Path | None = None, data_dir: str | Path | None = None) -> Path:
    """解析 SQLite 数据库文件路径。"""
    if db_path:
        return Path(db_path)
    env_db = os.environ.get("NOVEL_RADAR_DB") or os.environ.get("FANQIE_RADAR_DB")
    if env_db:
        return Path(env_db)
    base_dir = Path(data_dir) if data_dir else default_data_dir()
    return base_dir / DEFAULT_DB_NAME


def connect(db_path: str | Path | None = None, data_dir: str | Path | None = None) -> sqlite3.Connection:
    """打开数据库连接并确保表结构就绪。"""
    path = resolve_db_path(db_path, data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    init_schema(conn)
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """初始化三张核心表与索引。"""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS books (
            platform TEXT NOT NULL,
            book_id TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            author_id TEXT NOT NULL DEFAULT '',
            author TEXT NOT NULL DEFAULT '',
            channel TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT '',
            tags_json TEXT NOT NULL DEFAULT '[]',
            intro TEXT NOT NULL DEFAULT '',
            cover TEXT NOT NULL DEFAULT '',
            url TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT '',
            chapters INTEGER NOT NULL DEFAULT 0,
            word_count INTEGER NOT NULL DEFAULT 0,
            read_count INTEGER NOT NULL DEFAULT 0,
            last_publish_time INTEGER NOT NULL DEFAULT 0,
            created_on_platform TEXT NOT NULL DEFAULT '',
            detail_fetched_at TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (platform, book_id)
        );

        CREATE TABLE IF NOT EXISTS authors (
            platform TEXT NOT NULL,
            author_key TEXT NOT NULL,
            author_id TEXT NOT NULL DEFAULT '',
            author_name TEXT NOT NULL DEFAULT '',
            is_signed_god INTEGER NOT NULL DEFAULT 0,
            badge TEXT NOT NULL DEFAULT '',
            works_count INTEGER NOT NULL DEFAULT -1,
            max_old_reads INTEGER NOT NULL DEFAULT -1,
            profile_url TEXT NOT NULL DEFAULT '',
            fans_count INTEGER NOT NULL DEFAULT -1,
            total_words INTEGER NOT NULL DEFAULT -1,
            creation_days INTEGER NOT NULL DEFAULT -1,
            works_json TEXT NOT NULL DEFAULT '[]',
            checked_at TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (platform, author_key)
        );

        CREATE TABLE IF NOT EXISTS daily_ranks (
            platform TEXT NOT NULL,
            channel TEXT NOT NULL,
            rank_type TEXT NOT NULL DEFAULT 'new',
            rank_date TEXT NOT NULL,
            book_id TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT '',
            rank_pos INTEGER NOT NULL DEFAULT 0,
            rating REAL,
            reads INTEGER NOT NULL DEFAULT 0,
            reads_raw TEXT NOT NULL DEFAULT '',
            follow_count INTEGER,
            scraped_at TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (platform, channel, rank_type, rank_date, book_id)
        );

        CREATE TABLE IF NOT EXISTS imported_files (
            file_name TEXT PRIMARY KEY,
            file_mtime REAL NOT NULL,
            imported_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_daily_ranks_lookup
            ON daily_ranks (platform, channel, rank_type, rank_date);
        CREATE INDEX IF NOT EXISTS idx_daily_ranks_book
            ON daily_ranks (platform, book_id, rank_date);
        CREATE INDEX IF NOT EXISTS idx_books_author
            ON books (platform, author_id, author);
        """
    )
    # 老库平滑升级：补齐 Phase 2 新增列（SQLite 不支持 IF NOT EXISTS 加列）
    _ensure_columns(conn, "books", {
        "word_count": "INTEGER NOT NULL DEFAULT 0",
        "read_count": "INTEGER NOT NULL DEFAULT 0",
        "last_publish_time": "INTEGER NOT NULL DEFAULT 0",
    })
    _ensure_columns(conn, "authors", {
        "profile_url": "TEXT NOT NULL DEFAULT ''",
        "fans_count": "INTEGER NOT NULL DEFAULT -1",
        "total_words": "INTEGER NOT NULL DEFAULT -1",
        "creation_days": "INTEGER NOT NULL DEFAULT -1",
        "works_json": "TEXT NOT NULL DEFAULT '[]'",
    })
    conn.commit()


def _ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    """为已存在的表补齐缺失列（幂等）。"""
    existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
    for name, decl in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


def author_key_for(author_id: str = "", author: str = "") -> str:
    aid = (author_id or "").strip()
    if aid:
        return f"id:{aid}"
    name = (author or "").strip()
    return f"name:{name}" if name else ""


def classify_author(
    row: sqlite3.Row | dict | None,
    max_works: int = DEFAULT_MAX_AUTHOR_WORKS,
    min_old_reads: int = DEFAULT_MIN_OLD_READS,
) -> dict:
    """依据用户规则判定作家状态：仅过滤签约大神 / 历史作品数 > N 本 / 曾有万读老书的作者。

    返回值:
      status: 'established' | 'rookie' | 'pending'
      is_established: bool (未核验 pending 视为 False，避免误杀)
      reason: 简明原因标签
    """
    if not row:
        return {"status": "pending", "is_established": False, "reason": "待核验"}
    d = dict(row)
    signed = int(d.get("is_signed_god") or 0)
    works = int(d.get("works_count") if d.get("works_count") is not None else -1)
    old_reads = int(d.get("max_old_reads") if d.get("max_old_reads") is not None else -1)
    badge = (d.get("badge") or "").strip()

    if signed == 0 and works < 0 and old_reads < 0 and not d.get("checked_at"):
        return {"status": "pending", "is_established": False, "reason": "待核验"}

    reasons: list[str] = []
    if signed:
        reasons.append(badge or "签约大神")
    if works >= 0 and works > max_works:
        reasons.append(f"历史作品 {works} 本")
    if old_reads >= 0 and old_reads >= min_old_reads:
        reasons.append(f"老书在读 {old_reads / 10000:.1f}万")

    if reasons:
        return {"status": "established", "is_established": True, "reason": " · ".join(reasons)}
    return {"status": "rookie", "is_established": False, "reason": "潜力新人"}


def upsert_author(
    conn: sqlite3.Connection,
    platform: str,
    author_name: str,
    author_id: str = "",
    is_signed_god: bool = False,
    badge: str = "",
    works_count: int = -1,
    max_old_reads: int = -1,
    checked_at: str = "",
    profile_url: str = "",
    fans_count: int = -1,
    total_words: int = -1,
    creation_days: int = -1,
    works: list[dict] | None = None,
) -> str:
    """写入或更新作者档案（含主页核验字段），返回 author_key。"""
    key = author_key_for(author_id, author_name)
    if not key:
        return ""
    now_iso = checked_at or datetime.now().isoformat(timespec="seconds")
    works_json = json.dumps(works or [], ensure_ascii=False)
    with conn:
        conn.execute(
            """
            INSERT INTO authors (
                platform, author_key, author_id, author_name,
                is_signed_god, badge, works_count, max_old_reads,
                profile_url, fans_count, total_words, creation_days, works_json, checked_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(platform, author_key) DO UPDATE SET
                author_id = CASE WHEN excluded.author_id != '' THEN excluded.author_id ELSE authors.author_id END,
                author_name = CASE WHEN excluded.author_name != '' THEN excluded.author_name ELSE authors.author_name END,
                is_signed_god = excluded.is_signed_god,
                badge = CASE WHEN excluded.badge != '' THEN excluded.badge ELSE authors.badge END,
                works_count = excluded.works_count,
                max_old_reads = excluded.max_old_reads,
                profile_url = CASE WHEN excluded.profile_url != '' THEN excluded.profile_url ELSE authors.profile_url END,
                fans_count = excluded.fans_count,
                total_words = excluded.total_words,
                creation_days = excluded.creation_days,
                works_json = CASE WHEN excluded.works_json != '[]' THEN excluded.works_json ELSE authors.works_json END,
                checked_at = excluded.checked_at
            """,
            (
                platform,
                key,
                (author_id or "").strip(),
                (author_name or "").strip(),
                1 if is_signed_god else 0,
                (badge or "").strip(),
                int(works_count),
                int(max_old_reads),
                (profile_url or "").strip(),
                int(fans_count),
                int(total_words),
                int(creation_days),
                works_json,
                now_iso,
            ),
        )
    return key


def upsert_rank_snapshot(
    conn: sqlite3.Connection,
    platform: str,
    channel: str,
    rank_type: str,
    rank_date: str,
    books: list[dict],
    scraped_at: str = "",
) -> int:
    """将单次榜单快照写入 books 与 daily_ranks（幂等覆盖同日同榜记录）。"""
    norm_date = normalize_date(rank_date)
    if not norm_date:
        raise ValueError("rank_date 不能为空")
    now_iso = scraped_at or datetime.now().isoformat(timespec="seconds")

    # 同一本书若在单份快照跨多个分类出现，保留名次更靠前/在读更高的一条
    dedup: dict[str, dict] = {}
    for idx, raw in enumerate(books, 1):
        url = (raw.get("url") or "").strip()
        bid = str(raw.get("book_id") or raw.get("bookid") or "").strip() or _extract_bookid(url)
        if not bid:
            continue
        pos = int(raw.get("rank_pos") or idx)
        reads = parse_reads(raw.get("raw_reads") if raw.get("raw_reads") is not None else raw.get("reads"))
        old = dedup.get(bid)
        if old is None or pos < old["_pos"] or (pos == old["_pos"] and reads > old["_reads"]):
            item = dict(raw)
            item["_bid"] = bid
            item["_url"] = url
            item["_pos"] = pos
            item["_reads"] = reads
            dedup[bid] = item

    with conn:
        for b in dedup.values():
            bid = b["_bid"]
            title = (b.get("title") or "").strip()
            author = (b.get("author") or "").strip()
            author_id = str(b.get("author_id") or "").strip()
            cat = (b.get("category") or "").strip()
            tags = _parse_tags(b.get("tags"))
            tags_json = json.dumps(tags, ensure_ascii=False)
            intro = (b.get("intro") or "").strip()
            cover = (b.get("cover") or "").strip()
            url = b["_url"]
            status = (b.get("status") or "").strip()
            chapters = int(b.get("chapters") or 0) or 0
            word_count = int(b.get("word_count") or 0) or 0
            created_on = (b.get("created_on_platform") or "").strip()

            rating_val = b.get("rating", b.get("rank_score"))
            try:
                rating = float(rating_val) if rating_val not in (None, "", "暂无") else None
            except (TypeError, ValueError):
                rating = None
            follow_val = b.get("follow_count")
            follow_count = int(follow_val) if follow_val not in (None, "") else None
            reads_raw = str(b.get("reads") or b.get("reads_raw") or b["_reads"])

            conn.execute(
                """
                INSERT INTO books (
                    platform, book_id, title, author_id, author, channel, category,
                    tags_json, intro, cover, url, status, chapters, word_count,
                    created_on_platform, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(platform, book_id) DO UPDATE SET
                    title = CASE WHEN excluded.title != '' THEN excluded.title ELSE books.title END,
                    author_id = CASE WHEN excluded.author_id != '' THEN excluded.author_id ELSE books.author_id END,
                    author = CASE WHEN excluded.author != '' THEN excluded.author ELSE books.author END,
                    channel = CASE WHEN excluded.channel != '' THEN excluded.channel ELSE books.channel END,
                    category = CASE WHEN excluded.category != '' THEN excluded.category ELSE books.category END,
                    tags_json = CASE WHEN excluded.tags_json != '[]' THEN excluded.tags_json ELSE books.tags_json END,
                    intro = CASE WHEN excluded.intro != '' THEN excluded.intro ELSE books.intro END,
                    cover = CASE WHEN excluded.cover != '' THEN excluded.cover ELSE books.cover END,
                    url = CASE WHEN excluded.url != '' THEN excluded.url ELSE books.url END,
                    status = CASE WHEN excluded.status != '' THEN excluded.status ELSE books.status END,
                    chapters = CASE WHEN excluded.chapters > 0 THEN excluded.chapters ELSE books.chapters END,
                    word_count = CASE WHEN excluded.word_count > 0 THEN excluded.word_count ELSE books.word_count END,
                    created_on_platform = CASE WHEN excluded.created_on_platform != '' THEN excluded.created_on_platform ELSE books.created_on_platform END,
                    updated_at = excluded.updated_at
                """,
                (
                    platform, bid, title, author_id, author, channel, cat,
                    tags_json, intro, cover, url, status, chapters, word_count,
                    created_on, now_iso,
                ),
            )
            conn.execute(
                """
                INSERT INTO daily_ranks (
                    platform, channel, rank_type, rank_date, book_id, category,
                    rank_pos, rating, reads, reads_raw, follow_count, scraped_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(platform, channel, rank_type, rank_date, book_id) DO UPDATE SET
                    category = excluded.category,
                    rank_pos = excluded.rank_pos,
                    rating = COALESCE(excluded.rating, daily_ranks.rating),
                    reads = excluded.reads,
                    reads_raw = excluded.reads_raw,
                    follow_count = COALESCE(excluded.follow_count, daily_ranks.follow_count),
                    scraped_at = excluded.scraped_at
                """,
                (
                    platform, channel, rank_type, norm_date, bid, cat,
                    b["_pos"], rating, b["_reads"], reads_raw, follow_count, now_iso,
                ),
            )
    return len(dedup)


def update_book_detail(
    conn: sqlite3.Connection,
    platform: str,
    book_id: str,
    detail: dict,
    fetched_at: str = "",
) -> None:
    """写入书籍详情页补全字段（评分/标签/字数/累计阅读/简介等），幂等 upsert。"""
    bid = str(book_id or "").strip()
    if not bid:
        return
    now_iso = fetched_at or datetime.now().isoformat(timespec="seconds")
    tags = _parse_tags(detail.get("tags"))
    tags_json = json.dumps(tags, ensure_ascii=False)
    rating = detail.get("rating")
    try:
        rating_val = float(rating) if rating not in (None, "", "暂无") else None
    except (TypeError, ValueError):
        rating_val = None

    with conn:
        conn.execute(
            """
            INSERT INTO books (
                platform, book_id, title, author_id, author, category, tags_json,
                intro, cover, url, status, chapters, word_count, read_count,
                last_publish_time, detail_fetched_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(platform, book_id) DO UPDATE SET
                title = CASE WHEN excluded.title != '' THEN excluded.title ELSE books.title END,
                author_id = CASE WHEN excluded.author_id != '' THEN excluded.author_id ELSE books.author_id END,
                author = CASE WHEN excluded.author != '' THEN excluded.author ELSE books.author END,
                category = CASE WHEN excluded.category != '' THEN excluded.category ELSE books.category END,
                tags_json = CASE WHEN excluded.tags_json != '[]' THEN excluded.tags_json ELSE books.tags_json END,
                intro = CASE WHEN excluded.intro != '' THEN excluded.intro ELSE books.intro END,
                cover = CASE WHEN excluded.cover != '' THEN excluded.cover ELSE books.cover END,
                url = CASE WHEN excluded.url != '' THEN excluded.url ELSE books.url END,
                status = CASE WHEN excluded.status != '' THEN excluded.status ELSE books.status END,
                chapters = CASE WHEN excluded.chapters > 0 THEN excluded.chapters ELSE books.chapters END,
                word_count = CASE WHEN excluded.word_count > 0 THEN excluded.word_count ELSE books.word_count END,
                read_count = CASE WHEN excluded.read_count > 0 THEN excluded.read_count ELSE books.read_count END,
                last_publish_time = CASE WHEN excluded.last_publish_time > 0 THEN excluded.last_publish_time ELSE books.last_publish_time END,
                detail_fetched_at = excluded.detail_fetched_at,
                updated_at = excluded.updated_at
            """,
            (
                platform, bid,
                (detail.get("title") or "").strip(),
                str(detail.get("author_id") or "").strip(),
                (detail.get("author") or "").strip(),
                (detail.get("category") or "").strip(),
                tags_json,
                (detail.get("intro") or "").strip(),
                (detail.get("cover") or "").strip(),
                (detail.get("url") or "").strip(),
                (detail.get("status") or "").strip(),
                int(detail.get("chapters") or 0) or 0,
                int(detail.get("word_count") or 0) or 0,
                int(detail.get("read_count") or 0) or 0,
                int(detail.get("last_publish_time") or 0) or 0,
                now_iso,
                now_iso,
            ),
        )
        if rating_val is not None:
            conn.execute(
                "UPDATE daily_ranks SET rating = ? WHERE platform = ? AND book_id = ?",
                (rating_val, platform, bid),
            )


def _parse_json_filename(fname: str) -> tuple[str, str, str] | None:
    m = _JSON_NAME_FWD.match(fname)
    if m:
        return m.group(1), m.group(2), normalize_date(m.group(3))
    m = _JSON_NAME_REV.match(fname)
    if m:
        return m.group(2), m.group(1), normalize_date(m.group(3))
    return None


def migrate_json_file(conn: sqlite3.Connection, file_path: Path, platform: str = "fanqie") -> int:
    """将单个旧版 fanqie_*_ranks_*.json 快照导入 SQLite。"""
    meta = _parse_json_filename(file_path.name)
    if not meta:
        return 0
    channel, rank_type, file_date = meta
    data = json.loads(file_path.read_text(encoding="utf-8"))
    rank_date = normalize_date(data.get("date")) or file_date

    flat_books: list[dict] = []
    for cat in (data.get("categories") or []):
        cname = (cat.get("name") or "").strip()
        for idx, b in enumerate(cat.get("books") or [], 1):
            item = dict(b)
            item["category"] = cname or item.get("category") or ""
            item.setdefault("rank_pos", idx)
            flat_books.append(item)
    if data.get("books") is not None:
        for idx, b in enumerate(data.get("books") or [], 1):
            item = dict(b)
            item.setdefault("rank_pos", idx)
            flat_books.append(item)

    count = upsert_rank_snapshot(conn, platform, channel, rank_type, rank_date, flat_books)
    mtime = file_path.stat().st_mtime
    with conn:
        conn.execute(
            """
            INSERT INTO imported_files (file_name, file_mtime, imported_at)
            VALUES (?, ?, ?)
            ON CONFLICT(file_name) DO UPDATE SET
                file_mtime = excluded.file_mtime,
                imported_at = excluded.imported_at
            """,
            (file_path.name, mtime, datetime.now().isoformat(timespec="seconds")),
        )
    return count


def migrate_json_dir(conn: sqlite3.Connection, directory: Path, platform: str = "fanqie") -> dict[str, int]:
    """扫描目录中尚未导入或已更新的旧版 JSON 快照并增量导入 SQLite。"""
    if not directory.is_dir():
        return {"files": 0, "rows": 0}
    existing = {
        row["file_name"]: float(row["file_mtime"])
        for row in conn.execute("SELECT file_name, file_mtime FROM imported_files")
    }
    imported_files = 0
    imported_rows = 0
    for f in sorted(directory.glob("fanqie_*_ranks_*.json")):
        if f.name.startswith("fanqie_drama_ranks_"):
            continue
        if not _parse_json_filename(f.name):
            continue
        mtime = f.stat().st_mtime
        if f.name in existing and abs(existing[f.name] - mtime) < 1e-6:
            continue
        imported_rows += migrate_json_file(conn, f, platform=platform)
        imported_files += 1
    return {"files": imported_files, "rows": imported_rows}


def ensure_migrated(conn: sqlite3.Connection, data_dir: str | Path | None = None) -> None:
    """自动迁移数据目录中的旧 JSON；若仍为空库则导入内置 sample_data 兜底。"""
    target_dir = Path(data_dir) if data_dir else default_data_dir()
    migrate_json_dir(conn, target_dir)
    row = conn.execute("SELECT COUNT(*) AS c FROM daily_ranks").fetchone()
    if (row["c"] if row else 0) == 0:
        pkg_sample = Path(__file__).parent / "sample_data"
        if pkg_sample.is_dir():
            migrate_json_dir(conn, pkg_sample)


def list_dates(
    conn: sqlite3.Connection,
    platform: str = "",
    channel: str = "",
    rank_type: str = "new",
) -> list[str]:
    """返回已入库的榜单日期列表（降序 YYYY-MM-DD）。"""
    clauses, params = [], []
    if platform:
        clauses.append("platform = ?")
        params.append(platform)
    if channel:
        clauses.append("channel = ?")
        params.append(channel)
    if rank_type:
        clauses.append("rank_type = ?")
        params.append(rank_type)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = conn.execute(
        f"SELECT DISTINCT rank_date FROM daily_ranks {where} ORDER BY rank_date DESC",
        params,
    ).fetchall()
    return [r["rank_date"] for r in rows]


def list_platforms(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("SELECT DISTINCT platform FROM daily_ranks ORDER BY platform").fetchall()
    return [r["platform"] for r in rows] or ["fanqie"]


def list_categories(
    conn: sqlite3.Connection,
    platform: str = "",
    channel: str = "",
    rank_type: str = "new",
) -> list[str]:
    clauses, params = [], []
    if platform:
        clauses.append("platform = ?")
        params.append(platform)
    if channel:
        clauses.append("channel = ?")
        params.append(channel)
    if rank_type:
        clauses.append("rank_type = ?")
        params.append(rank_type)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = conn.execute(
        f"SELECT DISTINCT category FROM daily_ranks {where} ORDER BY category",
        params,
    ).fetchall()
    return [r["category"] for r in rows if r["category"]]


def _fetch_authors_map(conn: sqlite3.Connection, platform: str = "") -> dict[tuple[str, str], dict]:
    if platform:
        rows = conn.execute("SELECT * FROM authors WHERE platform = ?", (platform,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM authors").fetchall()
    out: dict[tuple[str, str], dict] = {}
    for r in rows:
        d = dict(r)
        out[(r["platform"], r["author_key"])] = d
        if r["author_name"]:
            out.setdefault((r["platform"], f"name:{r['author_name']}"), d)
    return out


def _author_for_book(authors_map: dict, platform: str, author_id: str, author_name: str) -> dict | None:
    if author_id:
        row = authors_map.get((platform, f"id:{author_id}"))
        if row:
            return row
    if author_name:
        return authors_map.get((platform, f"name:{author_name}"))
    return None


def _compute_delta(
    cur_reads: int,
    prev_reads: int | None,
    cur_follow: int | None,
    prev_follow: int | None,
    days_diff: int,
) -> dict:
    if prev_reads is None or days_diff <= 0:
        return {
            "reads_delta": None,
            "daily_reads_delta": None,
            "follow_delta": None,
            "daily_follow_delta": None,
            "delta_days": 0,
            "is_exact_daily": False,
        }
    r_delta = cur_reads - prev_reads
    daily_r = round(r_delta / days_diff)
    f_delta = None
    daily_f = None
    if cur_follow is not None and prev_follow is not None:
        f_delta = cur_follow - prev_follow
        daily_f = round(f_delta / days_diff)
    return {
        "reads_delta": r_delta,
        "daily_reads_delta": daily_r,
        "follow_delta": f_delta,
        "daily_follow_delta": daily_f,
        "delta_days": days_diff,
        "is_exact_daily": days_diff == 1,
    }


_PLATFORM_LABELS = {"fanqie": "番茄", "qimao": "七猫"}
_PLATFORM_METRICS = {"fanqie": "在读", "qimao": "热度"}


def platform_label(platform: str) -> str:
    return _PLATFORM_LABELS.get(platform, platform or "")


def metric_label(platform: str) -> str:
    return _PLATFORM_METRICS.get(platform, "在读")


def _row_to_book_dict(
    r: sqlite3.Row,
    author_info: dict,
    delta_info: dict,
    prev_pos: int | None = None,
    extra: dict | None = None,
) -> dict:
    tags = _parse_tags(r["tags_json"])
    pos = int(r["rank_pos"] or 0)
    delta_pos = (prev_pos - pos) if (prev_pos and pos) else None
    item = {
        "platform": r["platform"],
        "platform_label": platform_label(r["platform"]),
        "metric_label": metric_label(r["platform"]),
        "book_id": r["book_id"],
        "title": r["title"],
        "author_id": r["author_id"],
        "author": r["author"],
        "author_status": author_info["status"],
        "is_established": author_info["is_established"],
        "author_reason": author_info["reason"],
        "channel": r["channel"],
        "rank_type": r["rank_type"],
        "date": r["rank_date"],
        "category": r["category"] or r["book_category"],
        "rank_pos": pos,
        "delta_pos": delta_pos,
        "rating": r["rating"],
        "reads": int(r["reads"] or 0),
        "reads_raw": r["reads_raw"],
        "follow_count": r["follow_count"],
        "reads_delta": delta_info["reads_delta"],
        "daily_reads_delta": delta_info["daily_reads_delta"],
        "follow_delta": delta_info["follow_delta"],
        "daily_follow_delta": delta_info["daily_follow_delta"],
        "delta_days": delta_info["delta_days"],
        "is_exact_daily": delta_info["is_exact_daily"],
        "tags": tags,
        "intro": r["intro"],
        "intro_preview": (r["intro"] or "")[:120],
        "cover": r["cover"],
        "url": r["url"],
        "status": r["status"],
        "chapters": int(r["chapters"] or 0),
        "word_count": int(r["word_count"] or 0),
        "read_count": int(r["read_count"] or 0),
        "last_publish_time": int(r["last_publish_time"] or 0),
        "detail_fetched_at": r["detail_fetched_at"],
    }
    if extra:
        item.update(extra)
    return item


def _sort_items(items: list[dict], sort: str) -> list[dict]:
    if sort == "pos":
        return sorted(items, key=lambda x: (x["rank_pos"] or 999999, -x["reads"]))
    if sort == "rating":
        return sorted(
            items,
            key=lambda x: (x["rating"] is not None, x["rating"] or 0.0, x["reads"]),
            reverse=True,
        )
    if sort == "follow":
        return sorted(
            items,
            key=lambda x: (
                x["daily_follow_delta"] is not None,
                x["daily_follow_delta"] or 0,
                x["follow_count"] or 0,
                x["reads"],
            ),
            reverse=True,
        )
    if sort == "daily_delta":
        return sorted(
            items,
            key=lambda x: (
                x["daily_reads_delta"] is not None,
                x["daily_reads_delta"] or 0,
                x["reads"],
            ),
            reverse=True,
        )
    return sorted(items, key=lambda x: x["reads"], reverse=True)


def _matches_filters(
    item: dict,
    category: str = "",
    q: str = "",
    tag: str = "",
    status: str = "",
    min_reads: int = 0,
) -> bool:
    if category and item["category"] != category:
        return False
    if tag and not any(tag in t for t in item["tags"]):
        return False
    if status == "done" and "完结" not in (item["status"] or ""):
        return False
    if status == "serial" and (not item["status"] or "完结" in item["status"]):
        return False
    if min_reads and item["reads"] < min_reads:
        return False
    if q:
        kw = q.lower()
        hay = " ".join([
            item["title"],
            item["author"],
            item["intro"],
            " ".join(item["tags"]),
        ]).lower()
        if kw not in hay:
            return False
    return True


def query_books(
    conn: sqlite3.Connection,
    platform: str = "fanqie",
    channel: str = "female",
    rank_type: str = "new",
    target_date: str = "",
    start_date: str = "",
    end_date: str = "",
    category: str = "",
    q: str = "",
    tag: str = "",
    status: str = "",
    min_reads: int = 0,
    exclude_established: bool = True,
    max_works: int = DEFAULT_MAX_AUTHOR_WORKS,
    min_old_reads: int = DEFAULT_MIN_OLD_READS,
    sort: str = "daily_delta",
    limit: int = 300,
) -> dict:
    """按单日或日期范围查询新书榜，自动关联历史基线算日增量并过滤成名作家。"""
    norm_day = normalize_date(target_date)
    norm_start = normalize_date(start_date)
    norm_end = normalize_date(end_date)

    # 若传了单日且未传区间 → 单日模式；若传了区间任一端 → 区间模式；均未传 → 最新可用日
    if norm_start or norm_end:
        if not norm_start:
            norm_start = norm_end
        if not norm_end:
            norm_end = norm_start
        if norm_start > norm_end:
            norm_start, norm_end = norm_end, norm_start
        return _query_range(
            conn,
            platform=platform,
            channel=channel,
            rank_type=rank_type,
            start_date=norm_start,
            end_date=norm_end,
            category=category,
            q=q,
            tag=tag,
            status=status,
            min_reads=min_reads,
            exclude_established=exclude_established,
            max_works=max_works,
            min_old_reads=min_old_reads,
            sort=sort,
            limit=limit,
        )

    if not norm_day:
        dates = list_dates(conn, platform=platform, channel=channel, rank_type=rank_type)
        norm_day = dates[0] if dates else ""

    if not norm_day:
        return {
            "mode": "day",
            "date": "",
            "prev_date": "",
            "start_date": "",
            "end_date": "",
            "total_before_filter": 0,
            "filtered_established": 0,
            "count": 0,
            "items": [],
        }

    return _query_single_day(
        conn,
        platform=platform,
        channel=channel,
        rank_type=rank_type,
        target_date=norm_day,
        category=category,
        q=q,
        tag=tag,
        status=status,
        min_reads=min_reads,
        exclude_established=exclude_established,
        max_works=max_works,
        min_old_reads=min_old_reads,
        sort=sort,
        limit=limit,
    )


def _base_select_sql(where_clause: str) -> str:
    return f"""
        SELECT
            dr.platform, dr.channel, dr.rank_type, dr.rank_date, dr.book_id,
            dr.category, dr.rank_pos, dr.rating, dr.reads, dr.reads_raw, dr.follow_count,
            b.title, b.author_id, b.author, b.category AS book_category,
            b.tags_json, b.intro, b.cover, b.url, b.status, b.chapters,
            b.word_count, b.read_count, b.last_publish_time, b.detail_fetched_at
        FROM daily_ranks dr
        JOIN books b ON b.platform = dr.platform AND b.book_id = dr.book_id
        {where_clause}
    """


def _build_board_where(platform: str, channel: str, rank_type: str) -> tuple[list[str], list[Any]]:
    clauses, params = [], []
    if platform:
        clauses.append("dr.platform = ?")
        params.append(platform)
    if channel:
        clauses.append("dr.channel = ?")
        params.append(channel)
    if rank_type:
        clauses.append("dr.rank_type = ?")
        params.append(rank_type)
    return clauses, params


def _query_single_day(
    conn: sqlite3.Connection,
    platform: str,
    channel: str,
    rank_type: str,
    target_date: str,
    category: str,
    q: str,
    tag: str,
    status: str,
    min_reads: int,
    exclude_established: bool,
    max_works: int,
    min_old_reads: int,
    sort: str,
    limit: int,
) -> dict:
    clauses, params = _build_board_where(platform, channel, rank_type)
    clauses.append("dr.rank_date = ?")
    params.append(target_date)
    rows = conn.execute(_base_select_sql("WHERE " + " AND ".join(clauses)), params).fetchall()

    prev_clauses, prev_params = _build_board_where(platform, channel, rank_type)
    prev_clauses.append("dr.rank_date < ?")
    prev_params.append(target_date)
    prev_row = conn.execute(
        f"SELECT MAX(dr.rank_date) AS d FROM daily_ranks dr WHERE {' AND '.join(prev_clauses)}",
        prev_params,
    ).fetchone()
    prev_date = (prev_row["d"] or "") if prev_row else ""

    prev_map: dict[tuple[str, str], dict] = {}
    days_diff = 0
    if prev_date:
        days_diff = (date.fromisoformat(target_date) - date.fromisoformat(prev_date)).days
        p_clauses, p_params = _build_board_where(platform, channel, rank_type)
        p_clauses.append("dr.rank_date = ?")
        p_params.append(prev_date)
        for pr in conn.execute(
            f"SELECT dr.platform, dr.book_id, dr.reads, dr.follow_count, dr.rank_pos FROM daily_ranks dr WHERE {' AND '.join(p_clauses)}",
            p_params,
        ):
            prev_map[(pr["platform"], pr["book_id"])] = dict(pr)

    authors_map = _fetch_authors_map(conn, platform)
    total_before = 0
    filtered_est = 0
    items: list[dict] = []

    for r in rows:
        a_row = _author_for_book(authors_map, r["platform"], r["author_id"], r["author"])
        a_info = classify_author(a_row, max_works=max_works, min_old_reads=min_old_reads)
        prev = prev_map.get((r["platform"], r["book_id"]))
        delta = _compute_delta(
            int(r["reads"] or 0),
            int(prev["reads"] or 0) if prev else None,
            r["follow_count"],
            prev["follow_count"] if prev else None,
            days_diff,
        )
        item = _row_to_book_dict(
            r,
            a_info,
            delta,
            prev_pos=int(prev["rank_pos"] or 0) if prev else None,
            extra={"days_on_rank": 1, "first_date": target_date, "last_date": target_date},
        )
        if not _matches_filters(item, category=category, q=q, tag=tag, status=status, min_reads=min_reads):
            continue
        total_before += 1
        if exclude_established and a_info["is_established"]:
            filtered_est += 1
            continue
        items.append(item)

    items = _sort_items(items, sort)[:limit]
    return {
        "mode": "day",
        "date": target_date,
        "prev_date": prev_date,
        "start_date": target_date,
        "end_date": target_date,
        "total_before_filter": total_before,
        "filtered_established": filtered_est,
        "count": len(items),
        "items": items,
    }


def _query_range(
    conn: sqlite3.Connection,
    platform: str,
    channel: str,
    rank_type: str,
    start_date: str,
    end_date: str,
    category: str,
    q: str,
    tag: str,
    status: str,
    min_reads: int,
    exclude_established: bool,
    max_works: int,
    min_old_reads: int,
    sort: str,
    limit: int,
) -> dict:
    clauses, params = _build_board_where(platform, channel, rank_type)
    clauses.append("dr.rank_date >= ? AND dr.rank_date <= ?")
    params.extend([start_date, end_date])
    rows = conn.execute(
        _base_select_sql("WHERE " + " AND ".join(clauses)) + " ORDER BY dr.rank_date ASC",
        params,
    ).fetchall()

    grouped: dict[tuple[str, str], list[sqlite3.Row]] = {}
    for r in rows:
        grouped.setdefault((r["platform"], r["book_id"]), []).append(r)

    # 若区间内只有单天出现，尝试取区间首日之前的最近快照作为基线
    prev_clauses, prev_params = _build_board_where(platform, channel, rank_type)
    prev_clauses.append("dr.rank_date < ?")
    prev_params.append(start_date)
    prev_row = conn.execute(
        f"SELECT MAX(dr.rank_date) AS d FROM daily_ranks dr WHERE {' AND '.join(prev_clauses)}",
        prev_params,
    ).fetchone()
    prev_date = (prev_row["d"] or "") if prev_row else ""
    prev_map: dict[tuple[str, str], dict] = {}
    if prev_date:
        p_clauses, p_params = _build_board_where(platform, channel, rank_type)
        p_clauses.append("dr.rank_date = ?")
        p_params.append(prev_date)
        for pr in conn.execute(
            f"SELECT dr.platform, dr.book_id, dr.reads, dr.follow_count, dr.rank_pos FROM daily_ranks dr WHERE {' AND '.join(p_clauses)}",
            p_params,
        ):
            prev_map[(pr["platform"], pr["book_id"])] = dict(pr)

    authors_map = _fetch_authors_map(conn, platform)
    total_before = 0
    filtered_est = 0
    items: list[dict] = []

    for key, seq in grouped.items():
        first = seq[0]
        last = seq[-1]
        first_d = first["rank_date"]
        last_d = last["rank_date"]
        span_days = (date.fromisoformat(last_d) - date.fromisoformat(first_d)).days

        if span_days > 0:
            delta = _compute_delta(
                int(last["reads"] or 0),
                int(first["reads"] or 0),
                last["follow_count"],
                first["follow_count"],
                span_days,
            )
            prev_pos = int(first["rank_pos"] or 0)
        elif prev_date and key in prev_map:
            prev = prev_map[key]
            base_days = (date.fromisoformat(last_d) - date.fromisoformat(prev_date)).days
            delta = _compute_delta(
                int(last["reads"] or 0),
                int(prev["reads"] or 0),
                last["follow_count"],
                prev["follow_count"],
                base_days,
            )
            prev_pos = int(prev["rank_pos"] or 0)
        else:
            delta = _compute_delta(int(last["reads"] or 0), None, last["follow_count"], None, 0)
            prev_pos = None

        a_row = _author_for_book(authors_map, last["platform"], last["author_id"], last["author"])
        a_info = classify_author(a_row, max_works=max_works, min_old_reads=min_old_reads)
        best_pos = min((int(x["rank_pos"] or 9999) for x in seq), default=0)

        item = _row_to_book_dict(
            last,
            a_info,
            delta,
            prev_pos=prev_pos,
            extra={
                "days_on_rank": len(seq),
                "first_date": first_d,
                "last_date": last_d,
                "best_pos": best_pos,
            },
        )
        if not _matches_filters(item, category=category, q=q, tag=tag, status=status, min_reads=min_reads):
            continue
        total_before += 1
        if exclude_established and a_info["is_established"]:
            filtered_est += 1
            continue
        items.append(item)

    items = _sort_items(items, sort)[:limit]
    return {
        "mode": "range",
        "date": end_date,
        "prev_date": prev_date,
        "start_date": start_date,
        "end_date": end_date,
        "total_before_filter": total_before,
        "filtered_established": filtered_est,
        "count": len(items),
        "items": items,
    }


def get_book_detail(
    conn: sqlite3.Connection,
    book_id: str,
    platform: str = "fanqie",
    max_works: int = DEFAULT_MAX_AUTHOR_WORKS,
    min_old_reads: int = DEFAULT_MIN_OLD_READS,
) -> dict | None:
    """读取单本书完整详情 + 历史趋势序列。"""
    bid = (book_id or "").strip()
    if not bid:
        return None
    row = conn.execute(
        "SELECT * FROM books WHERE platform = ? AND book_id = ?",
        (platform, bid),
    ).fetchone()
    if row is None and platform:
        row = conn.execute("SELECT * FROM books WHERE book_id = ?", (bid,)).fetchone()
    if row is None:
        return None

    plat = row["platform"]
    authors_map = _fetch_authors_map(conn, plat)
    author_row = _author_for_book(authors_map, plat, row["author_id"], row["author"])
    a_info = classify_author(
        author_row,
        max_works=max_works,
        min_old_reads=min_old_reads,
    )
    a_row = author_row or {}
    history = get_book_history(conn, bid, platform=plat)
    latest_rank = history[-1] if history else {}

    return {
        "platform": plat,
        "platform_label": platform_label(plat),
        "metric_label": metric_label(plat),
        "book_id": row["book_id"],
        "title": row["title"],
        "author_id": row["author_id"],
        "author": row["author"],
        "author_status": a_info["status"],
        "is_established": a_info["is_established"],
        "author_reason": a_info["reason"],
        "author_badge": a_row.get("badge", ""),
        "author_works_count": a_row.get("works_count", -1),
        "author_max_old_reads": a_row.get("max_old_reads", -1),
        "author_fans_count": a_row.get("fans_count", -1),
        "author_profile_url": a_row.get("profile_url", ""),
        "author_checked_at": a_row.get("checked_at", ""),
        "channel": row["channel"],
        "category": row["category"],
        "tags": _parse_tags(row["tags_json"]),
        "intro": row["intro"],
        "cover": row["cover"],
        "url": row["url"],
        "status": row["status"],
        "chapters": int(row["chapters"] or 0),
        "word_count": int(row["word_count"] or 0),
        "read_count": int(row["read_count"] or 0),
        "last_publish_time": int(row["last_publish_time"] or 0),
        "detail_fetched_at": row["detail_fetched_at"],
        "rating": latest_rank.get("rating"),
        "reads": latest_rank.get("reads", 0),
        "follow_count": latest_rank.get("follow_count"),
        "daily_reads_delta": latest_rank.get("daily_reads_delta"),
        "rank_pos": latest_rank.get("rank_pos"),
        "date": latest_rank.get("date", ""),
        "history": history,
    }


def get_book_history(
    conn: sqlite3.Connection,
    book_id: str,
    platform: str = "fanqie",
    start_date: str = "",
    end_date: str = "",
) -> list[dict]:
    """返回单本书按日期升序排列的历史指标与逐日阅读增量。"""
    clauses = ["platform = ?", "book_id = ?"]
    params: list[Any] = [platform, book_id]
    if start_date:
        clauses.append("rank_date >= ?")
        params.append(normalize_date(start_date))
    if end_date:
        clauses.append("rank_date <= ?")
        params.append(normalize_date(end_date))
    rows = conn.execute(
        f"""
        SELECT rank_date, channel, rank_type, category, rank_pos, rating, reads, follow_count
        FROM daily_ranks
        WHERE {' AND '.join(clauses)}
        ORDER BY rank_date ASC, rank_type ASC
        """,
        params,
    ).fetchall()

    out: list[dict] = []
    prev_by_board: dict[tuple[str, str], sqlite3.Row] = {}
    for r in rows:
        bkey = (r["channel"], r["rank_type"])
        prev = prev_by_board.get(bkey)
        delta_reads = None
        daily_delta = None
        delta_days = 0
        if prev is not None:
            days = (date.fromisoformat(r["rank_date"]) - date.fromisoformat(prev["rank_date"])).days
            if days > 0:
                delta_days = days
                delta_reads = int(r["reads"] or 0) - int(prev["reads"] or 0)
                daily_delta = round(delta_reads / days)
        out.append({
            "date": r["rank_date"],
            "channel": r["channel"],
            "rank_type": r["rank_type"],
            "category": r["category"],
            "rank_pos": int(r["rank_pos"] or 0),
            "rating": r["rating"],
            "reads": int(r["reads"] or 0),
            "follow_count": r["follow_count"],
            "reads_delta": delta_reads,
            "daily_reads_delta": daily_delta,
            "delta_days": delta_days,
        })
        prev_by_board[bkey] = r
    return out


def stats(conn: sqlite3.Connection, db_path: Path | None = None) -> dict:
    """数据库概览统计。"""
    books_cnt = conn.execute("SELECT COUNT(*) AS c FROM books").fetchone()["c"]
    rows_cnt = conn.execute("SELECT COUNT(*) AS c FROM daily_ranks").fetchone()["c"]
    authors_cnt = conn.execute("SELECT COUNT(*) AS c FROM authors").fetchone()["c"]
    dates = list_dates(conn, rank_type="")
    platforms = list_platforms(conn)
    return {
        "available": rows_cnt > 0,
        "books": books_cnt,
        "rank_rows": rows_cnt,
        "authors": authors_cnt,
        "dates": dates,
        "date_count": len(dates),
        "last_date": dates[0] if dates else "",
        "first_date": dates[-1] if dates else "",
        "platforms": platforms,
        "db_path": str(db_path or resolve_db_path()),
    }
