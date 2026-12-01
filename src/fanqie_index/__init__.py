# -*- coding: utf-8 -*-
"""Novel Radar（小说新书雷达）：新书榜采集、历史库追踪、成名作家过滤与看板。

纯 Python 标准库（sqlite3 + urllib + http.server），零第三方运行时依赖。

子模块（按需懒加载，避免 `python -m` 运行子模块时重复导入）：
  storage   SQLite 历史存储 / JSON 快照迁移 / 日期与区间增量查询 / 成名作家过滤
  analysis  榜单品类热度聚合 / 多日趋势分析 / CSV 导出
  scraper   新书榜采集器（标准库 urllib，支持中断与指定日期标记）
  web       本地看板与 JSON/CSV 接口
"""
from . import storage
from .storage import (
    DEFAULT_MAX_AUTHOR_WORKS,
    DEFAULT_MIN_OLD_READS,
    classify_author,
    get_book_detail,
    get_book_history,
    list_dates,
    migrate_json_dir,
    normalize_date,
    parse_reads,
    query_books,
    stats,
    upsert_author,
    upsert_rank_snapshot,
)

__version__ = "0.5.0"

_LAZY = ("analysis", "scraper", "web", "enrich", "platforms")


def __getattr__(name):
    if name in _LAZY:
        import importlib
        mod = importlib.import_module(f".{name}", __name__)
        globals()[name] = mod
        return mod
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "analysis",
    "scraper",
    "storage",
    "web",
    "DEFAULT_MAX_AUTHOR_WORKS",
    "DEFAULT_MIN_OLD_READS",
    "classify_author",
    "get_book_detail",
    "get_book_history",
    "list_dates",
    "migrate_json_dir",
    "normalize_date",
    "parse_reads",
    "query_books",
    "stats",
    "upsert_author",
    "upsert_rank_snapshot",
]
