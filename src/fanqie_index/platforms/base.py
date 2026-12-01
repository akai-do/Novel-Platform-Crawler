# -*- coding: utf-8 -*-
"""平台适配器基类：统一榜单 / 详情 / 作者接口，供采集与补全调度使用。

新增平台只需实现 PlatformAdapter 协议并在 platforms/__init__.py 注册。
"""
from __future__ import annotations

import random
import threading
import time
import urllib.request
from dataclasses import dataclass
from typing import Protocol

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
]


@dataclass(frozen=True)
class RankSpec:
    channel: str      # female | male
    rank: str         # new | hot | read | over | collect | update
    label: str        # 人类可读榜单名
    entry: str = ""   # 平台内部入口参数（如番茄 entry_cat）


class PlatformAdapter(Protocol):
    name: str
    label: str
    metric_label: str
    rank_specs: list[RankSpec]

    def fetch_rank_books(self, channel: str, rank: str, limit: int = 30,
                         stop_event: threading.Event | None = None,
                         on_log=None) -> list[dict]:
        """抓取指定榜单（分页直到 limit），返回归一化书目列表（不含 platform 字段）。"""
        ...

    def fetch_book_detail(self, book_id: str) -> dict:
        """抓取单本书详情（评分/标签/字数/累计阅读/作者 ID 等）。"""
        ...

    def fetch_author_profile(self, author_id: str) -> dict:
        """抓取作者主页（作品数/徽章/作品列表/粉丝等）。"""
        ...


def http_get(url: str, referer: str = "", timeout: int = 20,
             headers: dict | None = None) -> str:
    """标准库 HTTP GET，返回 UTF-8 文本（自动处理 gzip）。"""
    hdr = {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": "text/html,application/json,*/*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Accept-Encoding": "gzip",
        "Connection": "close",
    }
    if referer:
        hdr["Referer"] = referer
    if headers:
        hdr.update(headers)
    req = urllib.request.Request(url, headers=hdr)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        if raw[:2] == b"\x1f\x8b":
            import gzip
            raw = gzip.decompress(raw)
        return raw.decode("utf-8", errors="replace")


def wait_or_stop(seconds: float, stop_event: threading.Event | None) -> bool:
    """等待；若停止事件触发返回 True。"""
    if seconds <= 0:
        return bool(stop_event and stop_event.is_set())
    if stop_event is None:
        time.sleep(seconds)
        return False
    return stop_event.wait(seconds)


def parse_cn_number(text) -> int:
    """'7.6万' / '1.2亿' / '12,345' -> int。"""
    import re
    if text is None:
        return 0
    s = str(text).replace(",", "").replace("，", "").strip()
    m = re.search(r"([\d.]+)\s*(万|亿)?", s)
    if not m:
        return 0
    val = float(m.group(1))
    if m.group(2) == "万":
        val *= 10_000
    elif m.group(2) == "亿":
        val *= 100_000_000
    return int(val)
