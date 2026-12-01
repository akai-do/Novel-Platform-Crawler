# -*- coding: utf-8 -*-
"""平台适配器注册表。"""
from __future__ import annotations

from .base import PlatformAdapter, RankSpec, http_get, parse_cn_number, wait_or_stop
from .fanqie import FanqieAdapter
from .qimao import QimaoAdapter

_ADAPTERS: dict[str, PlatformAdapter] = {
    FanqieAdapter.name: FanqieAdapter(),
    QimaoAdapter.name: QimaoAdapter(),
}


def get_adapter(name: str) -> PlatformAdapter:
    key = (name or "fanqie").strip().lower()
    adapter = _ADAPTERS.get(key)
    if adapter is None:
        raise ValueError(f"未知平台: {name}（可用：{', '.join(_ADAPTERS)}）")
    return adapter


def list_platforms() -> list[dict]:
    return [
        {
            "name": a.name,
            "label": a.label,
            "metric_label": a.metric_label,
            "ranks": [{"channel": s.channel, "rank": s.rank, "label": s.label} for s in a.rank_specs],
        }
        for a in _ADAPTERS.values()
    ]


__all__ = [
    "PlatformAdapter",
    "RankSpec",
    "FanqieAdapter",
    "QimaoAdapter",
    "get_adapter",
    "list_platforms",
    "http_get",
    "parse_cn_number",
    "wait_or_stop",
]
