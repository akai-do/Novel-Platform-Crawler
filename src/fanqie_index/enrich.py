# -*- coding: utf-8 -*-
"""详情与作者补全：书籍页评分/标签/字数/累计阅读 + 作者主页作品数与老书在读核验。

数据来源（均为公开页面 / 公开接口）：
  - 书籍详情接口：https://fanqienovel.com/api/book/info?bookId={id}（JSON，轻量）
  - 书籍详情页（兜底）：https://fanqienovel.com/page/{id}
  - 作者主页：https://fanqienovel.com/author-page/{author_id}（SSR HTML，字体加密，decode_text 解码）

说明：
  - 番茄网页端不公开「小说评分」与「追更人数」字段，解析器保留 rating/follow 能力，
    有值则写入，无值保持空，不伪造数据。
  - 成名作家判定：官方徽章含大神/金番/白金/殿堂等关键词，或历史作品数 > N，或名下老书累计阅读 ≥ 阈值。
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta

from . import storage as ST
from .scraper import _fetch, _parse_state, decode_text

# 官方徽章中出现这些词视为「签约大神」级作者（普通「番茄签约作家」不算）
GOD_BADGE_KEYWORDS = ("大神", "金番", "白金", "殿堂", "至尊", "名家", "明星")

DEFAULT_DETAIL_TTL_DAYS = 3
DEFAULT_AUTHOR_TTL_DAYS = 14
DEFAULT_MAX_OLD_PROBES = 5
DEFAULT_DETAIL_DELAY = 0.8
DEFAULT_AUTHOR_DELAY = 1.2

_BOOK_API = "https://fanqienovel.com/api/book/info?bookId={bid}"
_BOOK_PAGE = "https://fanqienovel.com/page/{bid}"
_AUTHOR_PAGE = "https://fanqienovel.com/author-page/{aid}"


def _dec(value) -> str:
    if value is None:
        return ""
    return decode_text(str(value))


def _parse_int(text: str) -> int:
    """'1,234,567' -> 1234567；'28.6万' -> 286000；'1.2亿' -> 120000000。"""
    if text is None:
        return 0
    s = str(text).replace(",", "").replace("，", "").strip()
    if not s:
        return 0
    m = re.match(r"([\d.]+)\s*(万|亿)?", s)
    if not m:
        return 0
    val = float(m.group(1))
    if m.group(2) == "万":
        val *= 10_000
    elif m.group(2) == "亿":
        val *= 100_000_000
    return int(val)


def _parse_categories(raw) -> list[dict]:
    if isinstance(raw, list):
        return [c for c in raw if isinstance(c, dict)]
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(decode_text(raw))
            if isinstance(parsed, list):
                return [c for c in parsed if isinstance(c, dict)]
        except json.JSONDecodeError:
            pass
    return []


def _split_category_tags(cats: list[dict], fallback_category: str = "") -> tuple[str, list[str]]:
    main = next((c for c in cats if c.get("MainCategory")), None)
    category = _dec(main.get("Name")) if main else _dec(fallback_category)
    tags: list[str] = []
    for c in cats:
        name = _dec(c.get("Name"))
        if name and name != category and name not in tags:
            tags.append(name)
    return category, tags[:10]


def _status_from_creation(value) -> str:
    v = str(value).strip()
    if v == "0":
        return "完结"
    if v == "1":
        return "连载中"
    return ""


def parse_book_info(data: dict, book_id: str = "") -> dict:
    """解析 /api/book/info 的 data 对象。"""
    cats = _parse_categories(data.get("categoryV2"))
    category, tags = _split_category_tags(cats, _dec(data.get("category")))
    bid = str(data.get("bookId") or book_id or "").strip()
    rating_raw = data.get("score", data.get("bookScore", data.get("rankScore")))
    rating = None
    if rating_raw not in (None, "", 0, "0"):
        try:
            rating = float(rating_raw)
        except (TypeError, ValueError):
            rating = None
    return {
        "book_id": bid,
        "title": _dec(data.get("bookName")),
        "author": _dec(data.get("authorName") or data.get("author")),
        "author_id": str(data.get("authorId") or data.get("creatorId") or "").strip(),
        "category": category,
        "tags": tags,
        "intro": _dec(data.get("abstract")).replace("\n", " "),
        "cover": str(data.get("thumbUri") or data.get("thumbUrl") or ""),
        "url": f"https://fanqienovel.com/page/{bid}" if bid else "",
        "status": _status_from_creation(data.get("creationStatus")),
        "chapters": int(data.get("chapterTotal") or 0) or 0,
        "word_count": int(data.get("wordNumber") or 0) or 0,
        "read_count": int(data.get("readCount") or 0) or 0,
        "last_publish_time": int(data.get("lastPublishTime") or 0) or 0,
        "rating": rating,
    }


def parse_book_page_state(state: dict, book_id: str = "") -> dict:
    """解析书籍详情页 __INITIAL_STATE__.page（接口不可用时的兜底）。"""
    page = state.get("page") or {}
    data = {
        "bookId": page.get("bookId") or book_id,
        "bookName": page.get("bookName"),
        "authorName": page.get("authorName") or page.get("author"),
        "authorId": page.get("authorId") or page.get("creatorId"),
        "category": page.get("category"),
        "categoryV2": page.get("categoryV2"),
        "abstract": page.get("abstract"),
        "thumbUri": page.get("thumbUri") or page.get("thumbUrl"),
        "creationStatus": page.get("creationStatus"),
        "chapterTotal": page.get("chapterTotal"),
        "wordNumber": page.get("wordNumber"),
        "readCount": page.get("readCount"),
        "lastPublishTime": page.get("lastPublishTime"),
        "score": page.get("score") or page.get("bookScore"),
    }
    return parse_book_info(data, book_id=book_id)


def fetch_book_detail(book_id: str, timeout: int = 20) -> dict:
    """抓取单本书详情（优先 JSON 接口，失败回退公开详情页）。"""
    bid = str(book_id or "").strip()
    if not bid:
        raise ValueError("book_id 不能为空")
    try:
        raw = _fetch(_BOOK_API.format(bid=bid), timeout=timeout)
        payload = json.loads(raw)
        data = payload.get("data") if isinstance(payload, dict) else None
        if isinstance(data, dict) and data.get("bookId"):
            return parse_book_info(data, book_id=bid)
    except Exception:
        pass
    html = _fetch(_BOOK_PAGE.format(bid=bid), timeout=timeout)
    state = _parse_state(html)
    detail = parse_book_page_state(state, book_id=bid)
    if not detail.get("title"):
        raise RuntimeError(f"无法解析书籍详情: {bid}")
    return detail


def _stat_value(decoded: str, label: str) -> int:
    m = re.search(
        r"<div>" + re.escape(label) + r"</div><div class=\"bottom\"><span[^>]*>([^<]*)</span><span class=\"unit\">([^<]*)</span>",
        decoded,
    )
    if not m:
        return -1
    return _parse_int(m.group(1))


def parse_author_html(raw_html: str, author_id: str = "") -> dict:
    """解析作者主页（SSR HTML，先整体字体解码）。"""
    dec = decode_text(raw_html or "")
    name_m = re.search(r'<h1 class="title[^"]*">([^<]+)</h1>', dec)
    name = name_m.group(1).strip() if name_m else ""
    badge_m = re.search(r'<div class="mark">([^<]*)</div>', dec)
    badge = badge_m.group(1).strip() if badge_m else ""

    works_m = re.search(r"全部作品（(\d+)）", dec)
    works_count = int(works_m.group(1)) if works_m else -1

    works: list[dict] = []
    for part in dec.split('<div class="book-item">')[1:]:
        t = re.search(r'<h2 class="title"><a href="/page/(\d+)"[^>]*>([^<]+)</a></h2>', part)
        if not t:
            continue
        bid, title = t.group(1), t.group(2).strip()
        st = re.search(r'<div class="status[^"]*">([\s\S]*?)</div>', part)
        status_text = re.sub(r"<!--.*?-->", "", st.group(1)).strip() if st else ""
        segs = [s.strip() for s in status_text.split("·") if s.strip()]
        status = segs[0] if segs else ""
        tags = segs[1:]
        wd = re.search(r'<span class="big[^"]*">([\d.,]+)</span><span class="text1">([^<]*)', part)
        word_count = _parse_int(wd.group(1) + ("万" if wd and "万" in wd.group(2) else "")) if wd else 0
        works.append({
            "book_id": bid,
            "title": title,
            "status": status,
            "tags": tags[:10],
            "word_count": word_count,
        })

    if works_count < 0:
        works_count = len(works)

    return {
        "author_id": str(author_id or "").strip(),
        "author_name": name,
        "badge": badge,
        "is_signed_god": any(k in badge for k in GOD_BADGE_KEYWORDS),
        "works_count": works_count,
        "fans_count": _stat_value(dec, "粉丝数"),
        "total_words": _stat_value(dec, "作品总字数"),
        "creation_days": _stat_value(dec, "创作天数"),
        "works": works,
        "profile_url": _AUTHOR_PAGE.format(aid=author_id) if author_id else "",
    }


def fetch_author_profile(author_id: str, timeout: int = 25) -> dict:
    """抓取作者主页并解析。"""
    aid = str(author_id or "").strip()
    if not aid:
        raise ValueError("author_id 不能为空")
    html = _fetch(_AUTHOR_PAGE.format(aid=aid), timeout=timeout)
    profile = parse_author_html(html, author_id=aid)
    if not profile["author_name"]:
        raise RuntimeError(f"无法解析作者主页: {aid}")
    return profile


def _is_fresh(iso_ts: str, ttl_days: int) -> bool:
    if ttl_days < 0:
        return False
    if not iso_ts:
        return False
    try:
        dt = datetime.fromisoformat(iso_ts)
    except ValueError:
        return False
    return datetime.now() - dt < timedelta(days=ttl_days)


def _wait(seconds: float, stop_event: threading.Event | None) -> bool:
    if seconds <= 0:
        return bool(stop_event and stop_event.is_set())
    if stop_event is None:
        time.sleep(seconds)
        return False
    return stop_event.wait(seconds)


def _book_detail_cached(
    conn: sqlite3.Connection,
    platform: str,
    book_id: str,
    ttl_days: int,
    force: bool,
    fetcher,
) -> dict | None:
    """读取/抓取单本书详情；新鲜缓存直接复用。"""
    row = conn.execute(
        "SELECT read_count, detail_fetched_at, word_count FROM books WHERE platform = ? AND book_id = ?",
        (platform, book_id),
    ).fetchone()
    if row and not force and int(row["read_count"] or 0) > 0 and _is_fresh(row["detail_fetched_at"], ttl_days):
        return {"book_id": book_id, "read_count": int(row["read_count"] or 0), "word_count": int(row["word_count"] or 0)}
    detail = fetcher(book_id)
    if detail:
        ST.update_book_detail(conn, platform, book_id, detail)
    return detail


def run_enrichment(
    conn: sqlite3.Connection,
    platform: str = "fanqie",
    target_date: str = "",
    channel: str = "",
    rank_type: str = "new",
    max_books: int = 60,
    detail_delay: float = DEFAULT_DETAIL_DELAY,
    author_delay: float = DEFAULT_AUTHOR_DELAY,
    detail_ttl_days: int = DEFAULT_DETAIL_TTL_DAYS,
    author_ttl_days: int = DEFAULT_AUTHOR_TTL_DAYS,
    max_old_probes: int = DEFAULT_MAX_OLD_PROBES,
    min_old_reads: int = ST.DEFAULT_MIN_OLD_READS,
    force: bool = False,
    stop_event: threading.Event | None = None,
    on_log=None,
    book_fetcher=None,
    author_fetcher=None,
) -> dict:
    """补全指定榜单书目的详情，并核验作者主页，写入 SQLite。

    book_fetcher(book_id) / author_fetcher(author_id) 可注入（测试用），默认走网络。
    """
    def log(msg: str) -> None:
        if on_log:
            on_log(msg)
        else:
            print(msg)

    from .platforms import get_adapter
    adapter = get_adapter(platform)
    book_fetcher = book_fetcher or adapter.fetch_book_detail
    author_fetcher = author_fetcher or adapter.fetch_author_profile

    norm_date = ST.normalize_date(target_date)
    if not norm_date:
        dates = ST.list_dates(conn, platform=platform, channel=channel, rank_type=rank_type)
        norm_date = dates[0] if dates else ""
    if not norm_date:
        log("✗ 数据库中没有可补全的榜单日期")
        return {"error": "no_date"}

    clauses = ["dr.platform = ?", "dr.rank_date = ?"]
    params: list = [platform, norm_date]
    if channel:
        clauses.append("dr.channel = ?")
        params.append(channel)
    if rank_type:
        clauses.append("dr.rank_type = ?")
        params.append(rank_type)
    rows = conn.execute(
        f"""
        SELECT dr.book_id, dr.channel, b.title, b.author, b.author_id,
               b.detail_fetched_at, b.read_count
        FROM daily_ranks dr
        JOIN books b ON b.platform = dr.platform AND b.book_id = dr.book_id
        WHERE {' AND '.join(clauses)}
        ORDER BY dr.rank_pos ASC
        """,
        params,
    ).fetchall()
    if not rows:
        log(f"✗ {norm_date} 没有匹配的榜单书目（channel={channel or '全部'} rank={rank_type or '全部'}）")
        return {"error": "no_books"}

    pending = []
    for r in rows:
        if force or not (_is_fresh(r["detail_fetched_at"], detail_ttl_days) and int(r["read_count"] or 0) > 0):
            pending.append(r)
    targets = pending[:max(0, int(max_books))]
    cached_count = len(rows) - len(pending)

    log(
        f"✓ 详情补全 {norm_date}：待抓取 {len(pending)} 本，本次上限 {len(targets)} 本"
        f"（已缓存 {cached_count} 本，剩余 {len(pending) - len(targets)} 本留待下次）"
    )
    stats = {"date": norm_date, "books_fetched": 0, "books_cached": cached_count,
             "books_pending": len(pending) - len(targets),
             "authors_fetched": 0, "authors_cached": 0, "errors": 0}

    # ── 1) 书籍详情 ──
    author_map: dict[str, dict] = {}
    current_by_author: dict[str, set[str]] = {}
    for i, r in enumerate(targets, 1):
        if stop_event and stop_event.is_set():
            log("⏹ 已停止详情补全")
            break
        bid = r["book_id"]
        try:
            detail = book_fetcher(bid)
            ST.update_book_detail(conn, platform, bid, detail)
            stats["books_fetched"] += 1
            aid = str(detail.get("author_id") or r["author_id"] or "").strip()
            aname = detail.get("author") or r["author"] or ""
            title = detail.get("title") or r["title"] or bid
            word = int(detail.get("word_count") or 0)
            tail = f" · {word / 10000:.1f}万字" if word else ""
            log(f"[详情] ({i}/{len(targets)}) 《{title}》{tail}")
        except Exception as e:
            stats["errors"] += 1
            aid = str(r["author_id"] or "").strip()
            aname = r["author"] or ""
            log(f"[详情] ({i}/{len(targets)}) ✗ {r['title'] or bid}: {type(e).__name__} {e}")
        if aid or aname:
            key = ST.author_key_for(aid, aname)
            author_map[key] = {"author_id": aid, "author_name": aname}
            current_by_author.setdefault(key, set()).add(bid)
        if _wait(detail_delay, stop_event):
            log("⏹ 已停止详情补全")
            break

    if stop_event and stop_event.is_set():
        return stats

    # 即使详情已缓存，也把本次范围内的作者纳入核验（作者缓存期内会直接跳过）
    known_names = {a["author_name"] for a in author_map.values() if a.get("author_name")}
    for r in rows[:max(0, int(max_books))]:
        key = ST.author_key_for(r["author_id"], r["author"])
        if not key:
            continue
        if not str(r["author_id"] or "").strip() and (r["author"] or "") in known_names:
            continue  # 详情已给出带 id 的作者，避免重复
        author_map.setdefault(key, {"author_id": str(r["author_id"] or "").strip(),
                                    "author_name": r["author"] or ""})
        current_by_author.setdefault(key, set()).add(r["book_id"])

    # ── 2) 作者主页核验 ──
    authors = list(author_map.items())
    log(f"✓ 作者核验：待抓取 {len(authors)} 位作者")
    for i, (key, a) in enumerate(authors, 1):
        if stop_event and stop_event.is_set():
            log("⏹ 已停止作者核验")
            break
        aid = a["author_id"]
        aname = a["author_name"]
        if not aid:
            stats["authors_cached"] += 1
            log(f"[作者] ({i}/{len(authors)}) {aname}：无 author_id，保留待核验")
            continue
        cached = conn.execute(
            "SELECT * FROM authors WHERE platform = ? AND author_key = ?",
            (platform, key),
        ).fetchone()
        if cached and not force and _is_fresh(cached["checked_at"], author_ttl_days):
            stats["authors_cached"] += 1
            continue
        try:
            profile = author_fetcher(aid)
            works = profile.get("works") or []
            works_count = int(profile.get("works_count") if profile.get("works_count") is not None else -1)
            if works_count < 0:
                works_count = len(works)

            # 老书累计阅读：排除本次榜单中的书，最多探测 N 本，命中阈值即提前结束
            own_ids = current_by_author.get(key, set())
            others = [w for w in works if str(w.get("book_id")) not in own_ids]
            max_old_reads = -1
            probed = 0
            for w in others[:max(0, int(max_old_probes))]:
                if stop_event and stop_event.is_set():
                    break
                try:
                    d = _book_detail_cached(conn, platform, w["book_id"], detail_ttl_days, force, book_fetcher)
                    if d is not None:
                        max_old_reads = max(max_old_reads, int(d.get("read_count") or 0))
                        probed += 1
                except Exception:
                    stats["errors"] += 1
                if max_old_reads >= min_old_reads:
                    break
                if _wait(detail_delay, stop_event):
                    break

            ST.upsert_author(
                conn,
                platform,
                profile.get("author_name") or aname,
                author_id=aid,
                is_signed_god=bool(profile.get("is_signed_god")),
                badge=profile.get("badge") or "",
                works_count=works_count,
                max_old_reads=max_old_reads,
                profile_url=profile.get("profile_url") or "",
                fans_count=int(profile.get("fans_count") if profile.get("fans_count") is not None else -1),
                total_words=int(profile.get("total_words") if profile.get("total_words") is not None else -1),
                creation_days=int(profile.get("creation_days") if profile.get("creation_days") is not None else -1),
                works=works[:20],
            )
            stats["authors_fetched"] += 1
            info = ST.classify_author(
                conn.execute("SELECT * FROM authors WHERE platform = ? AND author_key = ?", (platform, key)).fetchone(),
                max_works=ST.DEFAULT_MAX_AUTHOR_WORKS,
                min_old_reads=min_old_reads,
            )
            old_txt = f" · 老书在读 {max_old_reads / 10000:.1f}万" if max_old_reads >= 0 else ""
            log(f"[作者] ({i}/{len(authors)}) {profile.get('author_name') or aname}：{works_count}本{old_txt} · {profile.get('badge') or '无徽章'} → {info['reason']}")
        except Exception as e:
            stats["errors"] += 1
            log(f"[作者] ({i}/{len(authors)}) ✗ {aname}: {type(e).__name__} {e}")
        if _wait(author_delay, stop_event):
            log("⏹ 已停止作者核验")
            break

    log(
        f"✓ 补全完成：详情 {stats['books_fetched']} 本（缓存 {stats['books_cached']}，"
        f"剩余 {stats.get('books_pending', 0)}），作者 {stats['authors_fetched']} 位"
        f"（缓存 {stats['authors_cached']}），错误 {stats['errors']}"
    )
    return stats


def main() -> None:
    import argparse
    import contextlib
    import sys
    from pathlib import Path

    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    ap = argparse.ArgumentParser(description="小说详情/作者主页补全（写入 SQLite，多平台）")
    ap.add_argument("--data", default="", help="数据目录（默认 ./data）")
    ap.add_argument("--db", default="", help="SQLite 路径（默认 <data>/novel_radar.db）")
    ap.add_argument("--platform", choices=["fanqie", "qimao", "all"], default="fanqie", help="平台（默认 fanqie；all=依次补全）")
    ap.add_argument("--date", default="", help="补全哪一天的榜单（默认最新）")
    ap.add_argument("--channel", choices=["female", "male", ""], default="", help="只补全指定频道")
    ap.add_argument("--rank", choices=["new", "read", ""], default="new", help="榜单类型（默认 new）")
    ap.add_argument("--max-books", type=int, default=60, help="本次最多补全多少本（默认 60）")
    ap.add_argument("--detail-delay", type=float, default=DEFAULT_DETAIL_DELAY, help="详情请求间隔秒")
    ap.add_argument("--author-delay", type=float, default=DEFAULT_AUTHOR_DELAY, help="作者请求间隔秒")
    ap.add_argument("--refresh-days", type=int, default=DEFAULT_DETAIL_TTL_DAYS, help="详情缓存天数")
    ap.add_argument("--author-ttl-days", type=int, default=DEFAULT_AUTHOR_TTL_DAYS, help="作者缓存天数")
    ap.add_argument("--max-old-probes", type=int, default=DEFAULT_MAX_OLD_PROBES, help="每位作者最多探测几本老书")
    ap.add_argument("--force", action="store_true", help="忽略缓存强制重新抓取")
    a = ap.parse_args()

    data_dir = Path(a.data) if a.data else Path.cwd() / "data"
    db_path = Path(a.db) if a.db else None
    platforms = ["fanqie", "qimao"] if a.platform == "all" else [a.platform]
    with contextlib.closing(ST.connect(db_path=db_path, data_dir=data_dir)) as conn:
        ST.ensure_migrated(conn, data_dir=data_dir)
        for plat in platforms:
            run_enrichment(
                conn,
                platform=plat,
                target_date=a.date,
                channel=a.channel,
                rank_type=a.rank,
                max_books=a.max_books,
                detail_delay=a.detail_delay,
                author_delay=a.author_delay,
                detail_ttl_days=a.refresh_days,
                author_ttl_days=a.author_ttl_days,
                max_old_probes=a.max_old_probes,
                force=a.force,
            )


if __name__ == "__main__":
    main()
