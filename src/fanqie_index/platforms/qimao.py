# -*- coding: utf-8 -*-
"""七猫免费小说（qimao.com）平台适配器。

数据来源（均为公开页面 / 公开接口）：
  - 榜单接口：https://www.qimao.com/api/rank/book-list?is_girl=0|1&rank_type=2&date_type=1&page=1
  - 书籍详情：https://www.qimao.com/shuku/{book_id}/
  - 作者主页：https://www.qimao.com/zuozhe/{author_slug}/

七猫公开提供「评分」与「累计阅读/累计人气」，可补齐番茄缺失的评分维度。
"""
from __future__ import annotations

import json
import re
import threading
from datetime import datetime
from urllib.parse import unquote

from .base import RankSpec, http_get, parse_cn_number, wait_or_stop

RANK_MAP = {"hot": 1, "new": 2, "over": 3, "collect": 4, "update": 6}
RANK_LABEL = {"hot": "大热榜", "new": "新书榜", "over": "完结榜", "collect": "收藏榜", "update": "更新榜"}

_GOD_KEYWORDS = ("大神", "金番", "白金", "殿堂", "至尊", "超人气", "名家", "明星")

_AUTHOR_SLUG = re.compile(r"/zuozhe/([^/\"?#]+)/?")
_BOOK_ID = re.compile(r"/shuku/(\d+)/?")


def _slug_from_url(url: str) -> str:
    m = _AUTHOR_SLUG.search(url or "")
    return unquote(m.group(1)) if m else ""


def _status(is_over) -> str:
    v = str(is_over).strip()
    if v == "1":
        return "完结"
    if v == "0":
        return "连载中"
    return ""


def _parse_time(text: str) -> int:
    try:
        return int(datetime.strptime(text.strip(), "%Y-%m-%d %H:%M:%S").timestamp())
    except (ValueError, AttributeError):
        return 0


def _clean_text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or "")).strip()


def _fetch(url: str, timeout: int = 20) -> str:
    last_err = None
    for _ in range(3):
        try:
            return http_get(url, referer=url, timeout=timeout)
        except Exception as e:  # 网络抖动重试
            last_err = e
    raise last_err


def parse_rank_row(row: dict, channel: str, rank_pos: int) -> dict:
    """榜单接口单条 → 统一书目字典。"""
    number = str(row.get("number") or "").strip()
    unit = str(row.get("unit") or "").strip()
    heat = parse_cn_number(number + unit)
    words = parse_cn_number(row.get("words_num"))
    tags = []
    for key in ("category1_name", "category2_name"):
        name = str(row.get(key) or "").strip()
        if name and name not in tags:
            tags.append(name)
    return {
        "book_id": str(row.get("book_id") or "").strip(),
        "title": str(row.get("title") or "").strip(),
        "author": str(row.get("author") or "").strip(),
        "author_id": _slug_from_url(row.get("author_url", "")),
        "category": tags[-1] if tags else "",
        "tags": tags,
        "intro": str(row.get("intro") or "").replace("\r", " ").replace("\n", " ").strip(),
        "cover": str(row.get("image_link") or "").strip(),
        "url": str(row.get("book_url") or "").strip(),
        "status": _status(row.get("is_over")),
        "chapters": 0,
        "word_count": words,
        "reads": heat,
        "reads_raw": f"{number}{unit}热度" if number else "",
        "rating": None,
        "rank_pos": rank_pos,
        "channel": channel,
    }


def parse_book_html(html: str, book_id: str = "") -> dict:
    """解析七猫书籍详情页。"""
    rating = None
    m = re.search(r'class="score"[^>]*>\s*([\d.]+)', html)
    if m:
        try:
            rating = float(m.group(1))
        except ValueError:
            rating = None

    status = ""
    tags: list[str] = []
    m_tags = re.search(r'class="tags-wrap"[^>]*>([\s\S]*?)</div>', html)
    if m_tags:
        for block in re.findall(r'<em[^>]*>([\s\S]*?)</em>', m_tags.group(1)):
            name = _clean_text(block)
            if not name:
                continue
            if name in ("连载中", "已完结", "完结"):
                status = "完结" if "完结" in name else "连载中"
                continue
            if name == "签约作品" or name in tags:
                continue
            tags.append(name)
    if not status:
        status = "完结" if "已完结</em>" in html else ("连载中" if "连载中</em>" in html else "")

    word_count = read_count = pop = 0
    m_stats = re.search(r'class="statistics-wrap"[^>]*>([\s\S]*?)</div>', html)
    if m_stats:
        text = _clean_text(m_stats.group(1))
        mw = re.search(r"([\d.]+)\s*万字", text)
        if mw:
            word_count = parse_cn_number(mw.group(1) + "万")
        mr = re.search(r"([\d.]+)\s*万?次阅读", text)
        if mr:
            read_count = parse_cn_number(mr.group(1) + ("万" if "万次" in text else ""))
        mp = re.search(r"([\d.]+)\s*万?累计人气值", text)
        if mp:
            pop = parse_cn_number(mp.group(1) + ("万" if "万累计" in text else ""))

    intro = ""
    m_intro = re.search(r'class="book-introduction"[\s\S]*?<p[^>]*>([\s\S]*?)</p>', html)
    if m_intro:
        intro = _clean_text(m_intro.group(1))

    author_slug = ""
    m_author = re.search(r'href="https://www\.qimao\.com/zuozhe/([^/"]+)/"', html)
    if m_author:
        author_slug = unquote(m_author.group(1))
    author_name = ""
    m_an = re.search(r'class="author-name"[^>]*>\s*<a[^>]*>([^<]+)</a>', html)
    if m_an:
        author_name = m_an.group(1).strip()

    works_count = total_words = creation_days = -1
    m_aw = re.search(r'class="author-works-data-list[^"]*"[^>]*>([\s\S]*?)</ul>', html)
    if m_aw:
        text = _clean_text(m_aw.group(1))
        m1 = re.search(r"(\d+)\s*本\s*作品总数", text)
        if m1:
            works_count = int(m1.group(1))
        m2 = re.search(r"([\d.]+)\s*万\s*累计字数", text)
        if m2:
            total_words = parse_cn_number(m2.group(1) + "万")
        m3 = re.search(r"(\d+)\s*天\s*创作天数", text)
        if m3:
            creation_days = int(m3.group(1))

    chapters = 0
    m_ch = re.search(r"作品目录\s*(\d+)\s*章", _clean_text(html))
    if m_ch:
        chapters = int(m_ch.group(1))

    updated = ""
    m_up = re.search(r'class="update-time"[^>]*>([^<]+)</span>', html)
    if m_up:
        updated = m_up.group(1).strip()

    cover = ""
    m_cover = re.search(r'class="wrap-pic"[^>]*>\s*<img[^>]+src="([^"]+)"', html)
    if m_cover:
        cover = m_cover.group(1)

    title = ""
    m_title = re.search(r'class="title clearfix"[^>]*>\s*<span class="txt"[^>]*>([^<]+)</span>', html)
    if m_title:
        title = m_title.group(1).strip()

    bid = book_id or ""
    if not bid:
        m_bid = _BOOK_ID.search(html)
        if m_bid:
            bid = m_bid.group(1)

    return {
        "book_id": bid,
        "title": title,
        "author": author_name,
        "author_id": author_slug,
        "category": tags[-1] if tags else "",
        "tags": tags[:10],
        "intro": intro,
        "cover": cover,
        "url": f"https://www.qimao.com/shuku/{bid}/" if bid else "",
        "status": status,
        "chapters": chapters,
        "word_count": word_count,
        "read_count": read_count,
        "popularity": pop,
        "last_publish_time": _parse_time(updated),
        "rating": rating,
        "author_works_count": works_count,
        "author_total_words": total_words,
        "author_creation_days": creation_days,
    }


def parse_author_html(html: str, author_id: str = "") -> dict:
    """解析七猫作者主页。"""
    name = ""
    m_name = re.search(r'class="author-name[^"]*"[^>]*>\s*<span class="txt"[^>]*>([^<]+)</span>', html)
    if not m_name:
        m_name = re.search(r'class="author-name[^"]*"[^>]*>\s*<a[^>]*>([^<]+)</a>', html)
    if m_name:
        name = m_name.group(1).strip()
    if not name:
        m_title = re.search(r"<title>([^<]*)</title>", html, re.I)
        if m_title:
            name = re.split(r"的小说作品|[_\-|]", m_title.group(1))[0].strip()

    intro = ""
    m_intro = re.search(r'class="author-desc-(?:hidden-)?txt"[^>]*>([^<]+)<', html)
    if m_intro:
        intro = m_intro.group(1).strip()

    works_count = total_words = creation_days = -1
    stats_texts = re.findall(
        r'<li class="author-works-data-list-item"[^>]*>([\s\S]*?)</li>', html
    )
    for item in stats_texts:
        text = _clean_text(item)
        if "作品总数" in text:
            m = re.search(r"(\d+)", text)
            if m:
                works_count = int(m.group(1))
        elif "累计字数" in text:
            m = re.search(r"([\d.]+)", text)
            if m:
                total_words = parse_cn_number(m.group(1) + ("万" if "万" in text else ""))
        elif "创作天数" in text:
            m = re.search(r"(\d+)", text)
            if m:
                creation_days = int(m.group(1))

    works: list[dict] = []
    seen: set[str] = set()
    for m in re.finditer(r'href="(?:https://www\.qimao\.com)?/shuku/(\d+)/"[^>]*>([^<]+)<', html):
        bid, title = m.group(1), m.group(2).strip()
        if not title or bid in seen:
            continue
        seen.add(bid)
        works.append({"book_id": bid, "title": title})
    if works_count < 0:
        works_count = len(works)

    level = ""
    m_level = re.search(r'author_level:\s*"?(\d+)"?', html)
    if m_level:
        level = m_level.group(1)
    is_god = level == "888" or any(k in intro for k in _GOD_KEYWORDS)
    badge = "七猫超人气作家" if is_god else ("七猫签约作者" if "签约" in intro or "作者" in intro else "")

    return {
        "author_id": author_id,
        "author_name": name,
        "badge": badge,
        "is_signed_god": is_god,
        "works_count": works_count,
        "fans_count": -1,
        "total_words": total_words,
        "creation_days": creation_days,
        "works": works[:30],
        "profile_url": f"https://www.qimao.com/zuozhe/{author_id}/" if author_id else "",
    }


class QimaoAdapter:
    name = "qimao"
    label = "七猫免费小说"
    metric_label = "热度"
    rank_specs = [
        RankSpec("female", "new", "女频新书榜"),
        RankSpec("male", "new", "男频新书榜"),
        RankSpec("female", "hot", "女频大热榜"),
        RankSpec("male", "hot", "男频大热榜"),
    ]

    def fetch_rank_books(self, channel: str, rank: str, limit: int = 30,
                         stop_event: threading.Event | None = None,
                         on_log=None) -> list[dict]:
        def log(msg: str) -> None:
            if on_log:
                on_log(msg)
            else:
                print(msg)

        is_girl = 1 if channel == "female" else 0
        rank_type = RANK_MAP.get(rank, 2)
        rank_label = RANK_LABEL.get(rank, rank)
        out: list[dict] = []
        page = 1
        max_pages = max(1, (max(1, limit) + 19) // 20)
        while len(out) < limit and page <= max_pages:
            if stop_event and stop_event.is_set():
                break
            url = (
                "https://www.qimao.com/api/rank/book-list"
                f"?is_girl={is_girl}&rank_type={rank_type}&date_type=1&page={page}"
            )
            log(f"[七猫] {rank_label} (第 {page}/{max_pages} 页)")
            try:
                payload = json.loads(_fetch(url))
                table = ((payload.get("data") or {}).get("table_data")) or []
            except Exception as e:
                log(f"  ✗ 七猫榜单请求失败：{type(e).__name__} {e}")
                break
            if not table:
                break
            for i, row in enumerate(table, 1):
                if len(out) >= limit:
                    break
                item = parse_rank_row(row, channel, (page - 1) * 20 + i)
                if item["book_id"]:
                    out.append(item)
            page += 1
            if wait_or_stop(1.0, stop_event):
                break
        log(f"  ✓ {rank_label}：{len(out)} 本")
        return out

    def fetch_book_detail(self, book_id: str) -> dict:
        bid = str(book_id or "").strip()
        if not bid:
            raise ValueError("book_id 不能为空")
        html = _fetch(f"https://www.qimao.com/shuku/{bid}/")
        detail = parse_book_html(html, book_id=bid)
        if not detail.get("title"):
            raise RuntimeError(f"无法解析七猫书籍详情: {bid}")
        return detail

    def fetch_author_profile(self, author_id: str) -> dict:
        aid = str(author_id or "").strip()
        if not aid:
            raise ValueError("author_id 不能为空")
        from urllib.parse import quote
        html = _fetch(f"https://www.qimao.com/zuozhe/{quote(aid, safe='')}/")
        profile = parse_author_html(html, author_id=aid)
        if not profile.get("author_name"):
            raise RuntimeError(f"无法解析七猫作者主页: {aid}")
        return profile
