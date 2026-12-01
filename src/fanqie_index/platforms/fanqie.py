# -*- coding: utf-8 -*-
"""番茄小说（fanqie）平台适配器：包装既有采集与补全实现。"""
from __future__ import annotations

import threading

from .base import RankSpec


class FanqieAdapter:
    name = "fanqie"
    label = "番茄小说"
    metric_label = "在读"
    rank_specs = [
        RankSpec("female", "new", "女频新书榜"),
        RankSpec("male", "new", "男频新书榜"),
        RankSpec("female", "read", "女频阅读榜"),
        RankSpec("male", "read", "男频阅读榜"),
    ]

    def fetch_rank_books(self, channel: str, rank: str, limit: int = 30,
                         stop_event: threading.Event | None = None,
                         on_log=None) -> list[dict]:
        from .. import scraper as SCR
        config = next(
            (c for c in SCR.RANK_CONFIGS if c["channel"] == channel and c["rank"] == rank),
            None,
        )
        if config is None:
            raise ValueError(f"番茄不支持的榜单: channel={channel} rank={rank}")
        res = SCR.fetch_rank_categories(
            config,
            limit=limit,
            sleep_sec=1.0,
            stop_event=stop_event,
            on_log=on_log,
        )
        return res["books"]

    def fetch_book_detail(self, book_id: str) -> dict:
        from .. import enrich
        return enrich.fetch_book_detail(book_id)

    def fetch_author_profile(self, author_id: str) -> dict:
        from .. import enrich
        return enrich.fetch_author_profile(author_id)
