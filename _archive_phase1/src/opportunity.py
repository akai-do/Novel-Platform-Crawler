# -*- coding: utf-8 -*-
"""机会雷达：把「什么词热」升级成「什么词热、但还没被当成核心卖点写进书名」。

核心逻辑（不做「热词榜」，做「空白区间」）：
  需求 demand —— 一个词在榜单书目的书名+简介里出现的广度，按在读量级加权。
                 出现得越广、越集中在高在读的书上，说明读者越吃这一口。
  供给 saturation —— 一个词被多少本书写进「书名」。书名是卖点包装位：
                 一个词大量进书名 = 已经被写烂，读者开始审美疲劳。
  空白 gap —— 需求高 × 供给低。读者想要，但还没有人把它当核心卖点。
  组合空白 combo gap —— 两个词各自都热，却几乎没有一本书把两者同时写进书名。
                 「苟道 + 魔门」式选题的判断依据，不是看谁热，而是看「谁热但还没被组合」。

三个口径必须分清：
  - 进书名（title）：作者把元素当卖点写进了包装位 → 供给已发生。
  - 只在简介（intro）：元素存在于书里，但没被当成招牌 → 需求信号，未兑现为卖点。
  - 两者都没有：该词对本批榜单无意义（除非用户手动指定）。

纯标准库、纯函数；只做统计与排序，不生成任何内容。
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

from .scoring import GOLDEN_FINGER, TROPE

# ── 词表：在套路词/金手指词之外，补一批「赛道/流派」命名词 ──
# 只补真实存在的网文标签，不做同义扩展（同义判断是人的事，不是统计的事）。
EXTRA_LEXICON = [
    "苟道", "魔门", "魔宗", "魔教", "宗门", "仙门", "正道", "掌门", "长老",
    "师尊", "师姐", "师兄", "师妹", "剑修", "炼丹", "炼器", "阵法", "长生",
    "卧底", "苟住", "都市", "职场", "校园", "克苏鲁", "规则怪谈", "西幻",
    "综漫", "盗墓", "灵异", "无限流", "副本", "诡异", "天灾", "求生",
]

_CJK = re.compile(r"[\u4e00-\u9fff]")

# 无意义的高频虚词片段（全词匹配时丢弃）；不做单字过滤，避免误杀「我靠」这类真词。
STOP_GRAMS = {
    "我的", "我在", "我是", "我们", "你们", "他们", "她们", "什么", "怎么",
    "开始", "一个", "不是", "成了", "后我", "让我", "每天", "这本", "那本",
    "自己", "已经", "也是", "还是", "不能", "可以", "因为", "所以", "但是",
    "如果", "就是", "这样", "那样", "他的", "她的", "你的", "的人", "了一",
}
# 含这些虚字的片段几乎不可能是选题词
_STOP_CHARS = "的了吗呢吧啊呀哦嗯着过"

WORD_MIN_BOOKS = 3      # 至少出现在 3 本书里才进入词云
PAIR_MIN_DEMAND = 8.0   # 组合只考虑需求不低于此值的词，避免稀有词瞎配
MAX_PAIR_WORDS = 20     # 参与两两组合的词上限（20 词 = 190 对）


def _title(b: dict) -> str:
    return b.get("title") or ""


def _corpus(b: dict) -> str:
    return _title(b) + "\n" + (b.get("intro") or "")


def _grams(text: str, ns=(2, 3, 4)):
    t = "".join(_CJK.findall(text))
    for n in ns:
        for i in range(len(t) - n + 1):
            yield t[i:i + n]


def _boundary_ok(titles: list[str], g: str) -> bool:
    """边界熵过滤：片段若总被同一个字包着，它只是更长词的一部分。

    例：「生我」几乎总以「重/求生」开头 → 上一字 85% 以上是同一个人 → 丢弃。
    「苟道」「魔门」左右邻居分散 → 保留。
    """
    prev: Counter = Counter()
    nxt: Counter = Counter()
    for t in titles:
        i = t.find(g)
        while i >= 0:
            prev[t[i - 1] if i > 0 else "^"] += 1
            j = i + len(g)
            nxt[t[j] if j < len(t) else "$"] += 1
            i = t.find(g, i + 1)
    for c in (prev, nxt):
        total = sum(c.values())
        if total and max(c.values()) / total > 0.85:
            return False
    return True


def mine_title_words(books: list[dict], top: int = 40) -> list[dict]:
    """从书名里自动挖词（2-4 字），返回 [{word, count}]。

    中文没有空格，用 n-gram + 冗余裁剪 + 边界熵代替分词：
      - 一个片段若存在更长的父片段且父片段出现次数不低，只保留父片段；
      - 左右邻字过于单一时丢弃（只是更长词的碎片）。
    这样「苟道」「魔门」这类赛道词只要真的高频，就会自己浮出来，不依赖写死词表。
    """
    titles = ["".join(_CJK.findall(_title(b))) for b in books]
    titles = [t for t in titles if t]
    cnt: Counter = Counter()
    for t in titles:
        for g in set(_grams(t)):
            cnt[g] += 1
    # 父片段索引：supers[子串] = [(更长片段, 其次数)]
    supers: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for g, c in cnt.items():
        if len(g) < 3:
            continue
        for n in range(2, len(g)):
            for i in range(len(g) - n + 1):
                supers[g[i:i + n]].append((g, c))

    out = []
    for g, c in cnt.items():
        if c < WORD_MIN_BOOKS or g in STOP_GRAMS:
            continue
        if any(ch in _STOP_CHARS for ch in g):
            continue
        if any(c2 >= c and len(g2) > len(g) for g2, c2 in supers.get(g, ())):
            continue  # 只是更长片段的碎片
        out.append({"word": g, "count": c})
    out.sort(key=lambda x: (-x["count"], x["word"]))
    # 边界熵要对每个候选扫一遍书名，只跑最有希望的头部，避免大快照下 O(候选×书数)
    out = [x for x in out[:max(top * 4, 120)] if _boundary_ok(titles, x["word"])]
    return out[:top]


def _read_mass(books: list[dict]) -> float:
    return math.log10(1 + max(0, int(books.get("reads") or 0)))


def _median(vals: list[float]) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    return s[len(s) // 2]


def _zone(demand: float, saturation: float, d_cut: float, s_cut: float) -> str:
    """四象限：机会 / 红海 / 伪需求 / 冷门。"""
    if demand >= d_cut:
        return "opportunity" if saturation < s_cut else "crowded"
    return "false" if saturation >= s_cut else "cold"


def opportunity_radar(books: list[dict], focus: list[str] | None = None,
                      top_words: int = 36, top_pairs: int = 12,
                      min_books: int = WORD_MIN_BOOKS) -> dict:
    """机会雷达主函数。

    Args:
        books: 归一化书目（title/intro/reads/category 已由 schema 层补齐）。
        focus: 用户手动指定的词（如 ["苟道", "魔门"]），会被强制纳入并单独成表；
               词不在语料里也能出现，但需求为 0，会明确标注。
        top_words: 词云展示词数。
        top_pairs: 返回的组合条数。
        min_books: 自动纳入词云的最低出现书目数。

    Returns:
        {corpus, words, pairs, focus, focus_pairs, discovered, cuts}
    """
    books = [b for b in books if _title(b)]
    n = len(books)
    if n == 0:
        return {"corpus": {"books": 0}, "words": [], "pairs": [], "focus": [],
                "focus_pairs": [], "discovered": [], "cuts": {"demand": 0, "saturation": 0}}

    lexicon = list(dict.fromkeys(EXTRA_LEXICON + TROPE + GOLDEN_FINGER))
    focus = [w.strip() for w in (focus or []) if w and w.strip()]
    # 用户指定的词优先；词表词按出现频次纳入；再补自动挖词
    wanted = list(dict.fromkeys(focus + lexicon))

    any_idx: dict[str, set[int]] = defaultdict(set)
    title_idx: dict[str, set[int]] = defaultdict(set)
    any_cnt: Counter = Counter()
    title_cnt: Counter = Counter()
    demand_raw: dict[str, float] = defaultdict(float)
    order: dict[str, int] = {}

    for i, b in enumerate(books):
        t, c, m = _title(b), _corpus(b), _read_mass(b)
        for w in wanted:
            if w in c:
                any_idx[w].add(i)
                any_cnt[w] += 1
                demand_raw[w] += m
                order.setdefault(w, len(order))
                if w in t:
                    title_idx[w].add(i)
                    title_cnt[w] += 1

    # 自动挖词：只用来补充词表之外的新赛道词（已出现的词表词不重复计入）
    discovered = mine_title_words(books, top=60)
    for d in discovered:
        w = d["word"]
        if w in any_cnt:
            continue
        for i, b in enumerate(books):
            if w in _title(b):
                any_idx[w].add(i)
                title_idx[w].add(i)
                any_cnt[w] += 1
                title_cnt[w] += 1
                demand_raw[w] += _read_mass(b)
        if any_cnt[w]:
            order.setdefault(w, len(order))

    # 入选词云：用户指定词必留；其余按出现广度过滤
    keep = []
    for w in wanted:
        if w in any_cnt and (w in focus or any_cnt[w] >= min_books):
            keep.append(w)
    auto_pool = [d["word"] for d in discovered if d["word"] in any_cnt and d["word"] not in keep]
    auto_pool.sort(key=lambda w: (-any_cnt[w], w))
    keep += auto_pool

    max_d = max((demand_raw[w] for w in keep), default=0.0) or 1.0
    max_t = max((title_cnt[w] for w in keep), default=0) or 1

    all_words = []
    for w in keep:
        demand = round(100.0 * demand_raw[w] / max_d, 1)
        saturation = round(100.0 * title_cnt[w] / max_t, 1)
        gap = round(demand * (1.0 - saturation / 100.0), 1)
        all_words.append({
            "word": w,
            "demand": demand,
            "saturation": saturation,
            "gap": gap,
            "any_count": any_cnt[w],
            "title_count": title_cnt[w],
            "title_share": round(title_cnt[w] / n, 3),
            "forced": w in focus,
            "_i": order.get(w, 0),
        })
    all_words.sort(key=lambda x: (-x["demand"], x["word"]))

    # 象限切分：需求取「展示词」的中位数，供给固定切 35（≈ 头部词的三分之一书名占有率）。
    # 用展示词而不是全量词：否则中位数被长尾拉低，四象限只剩上一排（冷门/伪需求永远空）。
    shown = all_words[:top_words] + [x for x in all_words[top_words:] if x["forced"]]
    d_cut = round(_median([x["demand"] for x in shown]), 1)
    s_cut = 35.0
    for x in all_words:
        x["zone"] = _zone(x["demand"], x["saturation"], d_cut, s_cut)
        # 字号系数：前端直接用，避免再算一遍归一化
        x["size"] = round(0.9 + 1.6 * (x["demand"] / 100.0), 2)
        x.pop("_i", None)

    words = shown

    # ── 组合空白：两两交集 ──
    # 头部门槛：按在读取前 20%，用来区分「没人写过」和「有人写过但没进头部」
    reads_sorted = sorted((int(b.get("reads") or 0) for b in books), reverse=True)
    head_cut = reads_sorted[max(0, int(n * 0.2) - 1)] if reads_sorted else 0
    head_idx = {i for i, b in enumerate(books)
                if int(b.get("reads") or 0) > 0 and int(b.get("reads") or 0) >= head_cut}

    pool = [x["word"] for x in all_words if x["demand"] >= PAIR_MIN_DEMAND or x["forced"]]
    pool = pool[:MAX_PAIR_WORDS]
    for w in focus:  # 手动指定的词必须进池，即使需求低（用户想验证的词）
        if w not in pool and any_cnt.get(w):
            pool.append(w)

    def pair(a: str, b: str) -> dict | None:
        ai, bi = any_idx.get(a, set()), any_idx.get(b, set())
        if not ai or not bi:
            return None
        both_any = len(ai & bi)
        both_title = len(title_idx.get(a, set()) & title_idx.get(b, set()))
        # 头部作品里把两者同时写进书名 = 「已有人用它跑出头部」，直接否掉「没有头部组合」的判断
        both_title_head = len(title_idx.get(a, set()) & title_idx.get(b, set()) & head_idx)
        exp_any = len(ai) * len(bi) / n
        exp_title = title_cnt[a] * title_cnt[b] / n
        lift = round(both_any / exp_any, 2) if exp_any > 0 else 0.0
        # 组合率：用较少见的那个词时，有多大比例也带另一个词。
        # 0 = 两个词在榜上从不同框（真正的空白组合）；越高 = 越常被一起写。
        combo_rate = both_any / min(len(ai), len(bi))
        title_cover = min(1.0, both_title / exp_title) if exp_title > 0 else 0.0
        min_d = min(demand_raw[a] / max_d * 100, demand_raw[b] / max_d * 100)
        # 头部折扣：已有头部作品把两者写进书名，就不再是「没人验证过的空白」
        head_discount = 1.0 - min(1.0, both_title_head / 3.0)
        gap_score = round(min_d * (1.0 - combo_rate) * head_discount, 1)
        if combo_rate >= 0.35:
            zone = "combo"       # 已被反复组合 → 红海组合
        elif combo_rate <= 0.2 and min_d >= 20 and not both_title_head:
            zone = "gap"         # 各自都热、几乎不同框、也没有头部组合 → 空白
        else:
            zone = "neutral"
        return {"a": a, "b": b, "min_demand": round(min_d, 1),
                "both_any": both_any, "both_title": both_title,
                "both_title_head": both_title_head,
                "combo_rate": round(combo_rate, 2),
                "expected_any": round(exp_any, 1), "expected_title": round(exp_title, 1),
                "lift": lift, "title_cover": round(title_cover, 2),
                "gap_score": gap_score, "zone": zone}

    pairs = []
    for i in range(len(pool)):
        for j in range(i + 1, len(pool)):
            p = pair(pool[i], pool[j])
            if p:
                pairs.append(p)
    pairs.sort(key=lambda x: (-x["gap_score"], x["combo_rate"], x["a"], x["b"]))

    # 每组组合给 2 个已经在简介里同时出现的书，作为「元素已同框、只是没打包」的证据
    by_bid = {i: b.get("title") for i, b in enumerate(books)}
    for p in pairs:
        ids = sorted(any_idx[p["a"]] & any_idx[p["b"]])
        p["examples"] = [by_bid[i] for i in ids[:2] if by_bid.get(i)]

    # 用户指定词的单独结果（不受 top_words 截断影响）
    focus_rows = [x for x in all_words if x["word"] in focus]
    for w in focus:
        if not any(x["word"] == w for x in focus_rows):
            focus_rows.append({"word": w, "demand": 0.0, "saturation": 0.0, "gap": 0.0,
                               "any_count": 0, "title_count": 0, "title_share": 0.0,
                               "zone": "missing", "size": 0.9, "forced": True})
    focus_pairs = []
    for i in range(len(focus)):
        for j in range(i + 1, len(focus)):
            p = pair(focus[i], focus[j])
            if p:
                focus_pairs.append(p)

    return {
        "corpus": {"books": n, "with_intro": sum(1 for b in books if b.get("intro")),
                   "date": books[0].get("date", "")},
        "cuts": {"demand": d_cut, "saturation": s_cut},
        "words": words,
        "pairs": pairs[:top_pairs],
        "focus": focus_rows,
        "focus_pairs": focus_pairs,
        "discovered": discovered[:20],
    }
