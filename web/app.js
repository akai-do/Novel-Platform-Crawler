/* 新书雷达 Novel Radar · 前端工作台（纯原生 JS，零第三方依赖） */
const state = {
  platform: "fanqie",
  channel: "female",
  rank: "new",
  dateMode: "day", // "day" | "range"
  date: "",
  startDate: "",
  endDate: "",
  q: "",
  category: "",
  tag: "",
  status: "",
  min_reads: 0,
  excludeEstablished: true,
  maxWorks: 2,
  sort: "daily_delta",
};

const CAND_KEY = "fi_candidates";
let candidates = JSON.parse(localStorage.getItem(CAND_KEY) || "[]");

const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtNum = n => {
  n = Number(n) || 0;
  const abs = Math.abs(n);
  const sign = n < 0 ? "-" : "";
  if (abs >= 1e8) return sign + (abs / 1e8).toFixed(1) + "亿";
  if (abs >= 1e4) return sign + (abs / 1e4).toFixed(1) + "万";
  return String(n);
};
const fmtDelta = (val, days = 1, label = "") => {
  if (val === null || val === undefined) return `<span class="delta-pill base">首日基线</span>`;
  const n = Number(val);
  const sign = n > 0 ? "+" : "";
  const cls = n > 0 ? "up" : n < 0 ? "down" : "flat";
  const unit = label ? label : "";
  const tail = days > 1 ? `${unit}/日(${days}d均值)` : `${unit}/日`;
  return `<span class="delta-pill ${cls}">${sign}${fmtNum(n)}${tail}</span>`;
};

function buildQueryParams(extra = {}) {
  const p = {
    platform: state.platform,
    channel: state.channel,
    rank: state.rank,
    sort: state.sort,
    exclude_established: state.excludeEstablished ? "1" : "0",
    max_works: String(state.maxWorks),
    top: "300",
    ...extra,
  };
  if (state.dateMode === "range") {
    if (state.startDate) p.start_date = state.startDate;
    if (state.endDate) p.end_date = state.endDate;
  } else if (state.date) {
    p.date = state.date;
  }
  if (state.q) p.q = state.q;
  if (state.category) p.category = state.category;
  if (state.tag) p.tag = state.tag;
  if (state.status) p.status = state.status;
  if (state.min_reads) p.min_reads = String(state.min_reads);
  return new URLSearchParams(p).toString();
}

async function api(path, extra = {}) {
  const r = await fetch(`/api/${path}?${buildQueryParams(extra)}`);
  return r.json();
}

function coverHTML(b, cls) {
  return `<div class="cover ${cls}">` +
    (b.cover ? `<img src="${esc(b.cover)}" loading="lazy" alt="" onerror="this.parentNode.classList.add('noimg')">` : "") +
    `<span class="ph">无封面</span></div>`;
}

function authorBadgeHTML(b) {
  if (b.author_status === "established") {
    return `<span class="author-pill est" title="${esc(b.author_reason || "已成名作家")}">${esc(b.author_reason || "成名作家")}</span>`;
  }
  if (b.author_status === "rookie") {
    return `<span class="author-pill rookie">潜力新人</span>`;
  }
  return `<span class="author-pill pending" title="Phase 2 接入作者主页后自动核验">作者待核验</span>`;
}

function badgeHTML(b) {
  let h = "";
  if (b.rating !== null && b.rating !== undefined) {
    h += `<span class="badge rating">★ ${Number(b.rating).toFixed(1)}</span>`;
  }
  if (b.word_count) {
    h += `<span class="badge words">${(b.word_count / 10000).toFixed(1)}万字</span>`;
  } else if (b.chapters) {
    h += `<span class="badge words">${b.chapters}章</span>`;
  }
  if (b.follow_count !== null && b.follow_count !== undefined) {
    const fDelta = b.daily_follow_delta !== null && b.daily_follow_delta !== undefined
      ? ` (${b.daily_follow_delta >= 0 ? "+" : ""}${fmtNum(b.daily_follow_delta)}/日)` : "";
    h += `<span class="badge follow">追更 ${fmtNum(b.follow_count)}${fDelta}</span>`;
  }
  if (b.status) {
    h += b.status.includes("完结") ? `<span class="badge done">完结</span>` : `<span class="badge serial">连载</span>`;
  }
  if (b.days_on_rank && b.days_on_rank > 1) {
    h += `<span class="badge days">在榜${b.days_on_rank}天</span>`;
  }
  h += authorBadgeHTML(b);
  (b.tags || []).slice(0, 3).forEach(t => {
    h += `<span class="badge tag-chip" data-tag="${esc(t)}">#${esc(t)}</span>`;
  });
  return h ? `<div class="bbadges">${h}</div>` : "";
}

function cardHTML(b, i = 0) {
  const starred = candidates.includes(b.book_id);
  const tier = b.reads >= 5e5 ? "t1" : b.reads >= 1e5 ? "t2" : "t3";
  const posMark = b.rank_pos ? `#${b.rank_pos}` : "";
  const deltaPos = b.delta_pos ? (b.delta_pos > 0 ? ` ↑${b.delta_pos}` : ` ↓${Math.abs(b.delta_pos)}`) : "";
  const metric = b.metric_label || "在读";
  const plat = state.platform === "all" && b.platform_label ? `${esc(b.platform_label)} · ` : "";
  return `<div class="bcard${starred ? " starred" : ""}" data-bid="${esc(b.book_id)}" data-platform="${esc(b.platform || "")}" style="--i:${i % 10}">
    ${coverHTML(b, "bcover")}
    <div class="bbody">
      <div class="btitle lnk" data-bid="${esc(b.book_id)}" data-platform="${esc(b.platform || "")}" title="${esc(b.title)}">${esc(b.title)}</div>
      <div class="bmeta">${plat}${esc(b.author || "—")} · ${esc(b.category || "—")} ${posMark ? `· <span class="pos-tag">${posMark}${deltaPos}</span>` : ""}</div>
      <div class="metric-row">
        <span class="breads ${tier}">${fmtNum(b.reads)}<span class="u">${esc(metric)}</span></span>
        ${fmtDelta(b.daily_reads_delta, b.delta_days || 1, metric)}
      </div>
      ${badgeHTML(b)}
      <div class="bintro lnk" data-bid="${esc(b.book_id)}" data-platform="${esc(b.platform || "")}" title="点击看完整简介与历史曲线">${esc(b.intro_preview || "")}</div>
    </div>
    <button class="star${starred ? " on" : ""}" data-bid="${esc(b.book_id)}" title="收藏候选">${starred ? "★" : "☆"}</button>
  </div>`;
}

function skeletonHTML(n = 6) {
  return Array(n).fill(0).map(() => `<div class="bcard skel">
    <div class="cover bcover"><div class="sk" style="position:absolute;inset:0"></div></div>
    <div class="bbody">
      <div class="sk" style="height:15px;width:72%"></div>
      <div class="sk" style="height:11px;width:42%"></div>
      <div class="sk" style="height:20px;width:34%"></div>
      <div class="sk" style="height:11px;width:88%"></div>
    </div></div>`).join("");
}

function groupByCat(items) {
  const order = [], map = {};
  for (const b of items) {
    const c = b.category || "未分类";
    if (!map[c]) { map[c] = []; order.push(c); }
    map[c].push(b);
  }
  return order.map(c => ({ cat: c, books: map[c] }));
}

function anchorId(cat) { return "sec-" + encodeURIComponent(cat); }
let _catObs = null;

function renderStatusStrip(d) {
  const el = document.getElementById("statusStrip");
  const metric = (d.items && d.items[0] && d.items[0].metric_label)
    || (state.platform === "qimao" ? "热度" : state.platform === "fanqie" ? "在读" : "指标");
  const dateLabel = d.mode === "range"
    ? `区间 <b>${esc(d.start_date)}</b> ~ <b>${esc(d.end_date)}</b>`
    : `日期 <b>${esc(d.date || "—")}</b>${d.prev_date ? `（对比基线 ${esc(d.prev_date)}）` : `（暂无前日基线，仅展示当日${metric}）`}`;
  const estTxt = d.filtered_established ? ` · 已过滤成名作家 <b>${d.filtered_established}</b> 本` : "";
  const mixTxt = state.platform === "all" ? " · 跨平台指标口径不同（在读 / 热度）" : "";
  el.innerHTML = `${dateLabel} · 当前展示 <b>${d.count}</b> 本${estTxt}${mixTxt}`;
}

function renderActiveBar() {
  const bar = document.getElementById("activeBar");
  const chips = [];
  if (state.q) chips.push(["q", `搜索「${state.q}」`]);
  if (state.category) chips.push(["category", `品类「${state.category}」`]);
  if (state.tag) chips.push(["tag", `标签「#${state.tag}」`]);
  if (state.status) chips.push(["status", state.status === "done" ? "完结" : "连载中"]);
  if (state.min_reads) chips.push(["min_reads", `≥${fmtNum(state.min_reads)}在读`]);
  bar.hidden = !chips.length;
  bar.innerHTML = chips.map(([k, label]) => `<button class="fchip" data-clear="${k}"><b>✕</b>${esc(label)}</button>`).join("");
}

async function renderGrid() {
  renderActiveBar();
  const box = document.getElementById("sections");
  box.innerHTML = `<div class="book-grid">${skeletonHTML(6)}</div>`;
  const d = await api("books");
  if (d.error) {
    box.innerHTML = `<div class="empty">${esc(d.error)}</div>`;
    return;
  }

  // 同步品类下拉
  const sel = document.getElementById("catSel");
  const curCat = sel.value;
  sel.innerHTML = `<option value="">全部品类</option>` + (d.categories || []).map(c => `<option value="${esc(c)}">${esc(c)}</option>`).join("");
  sel.value = curCat;

  renderStatusStrip(d);

  (window._candIndex ||= {});
  (d.items || []).forEach(b => { if (b.book_id) window._candIndex[b.book_id] = b; });

  const nav = document.getElementById("catNav");
  if (!d.count) {
    box.innerHTML = `<div class="empty" style="padding:40px 0">该日期或筛选条件下暂无数据，可调整日期或点击「🔍 扫榜」采集</div>`;
    nav.hidden = true;
    nav.innerHTML = "";
    return;
  }

  // 按日增量/评分/在读全局排序时不拆散分组，只有按「名次」或选了全部分类时才按品类分节
  const shouldGroup = state.sort === "pos" && !state.category && !state.q && !state.tag;
  if (!shouldGroup) {
    nav.hidden = true;
    nav.innerHTML = "";
    box.innerHTML = `<div class="book-grid">${d.items.map((b, i) => cardHTML(b, i)).join("")}</div>`;
    return;
  }

  const groups = groupByCat(d.items);
  nav.hidden = groups.length < 2;
  nav.innerHTML = groups.map((g, i) => `<button class="cn-chip${i === 0 ? " on" : ""}" data-target="${anchorId(g.cat)}">${esc(g.cat)}<span>${g.books.length}</span></button>`).join("");

  box.innerHTML = groups.map(g => `<section class="cat-sec" id="${anchorId(g.cat)}">
    <div class="sec-head"><span class="sec-cat">${esc(g.cat)}</span><span class="sec-n">${g.books.length} 本</span></div>
    <div class="book-grid">${g.books.map((b, i) => cardHTML(b, i)).join("")}</div>
  </section>`).join("");

  if (_catObs) _catObs.disconnect();
  _catObs = new IntersectionObserver(entries => {
    const hit = entries.filter(e => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)[0];
    if (!hit) return;
    document.querySelectorAll(".cn-chip").forEach(c => c.classList.toggle("on", c.dataset.target === hit.target.id));
  }, { rootMargin: "-140px 0px -60% 0px" });
  document.querySelectorAll(".cat-sec").forEach(s => _catObs.observe(s));
}

async function renderHeat() {
  const d = await api("heat", { top: 20 });
  const list = d.items || [];
  const max = Math.max(...list.map(h => h.total_reads || 0), 1);
  document.getElementById("heatList").innerHTML = list.length
    ? list.map(h => `<div class="bar-row${state.category === h.category ? " on" : ""}" data-cat="${esc(h.category)}">
        <div class="b-name" title="${esc(h.category)}">${esc(h.category)}</div>
        <div class="bar-track"><div class="bar-fill" style="width:${(100 * (h.total_reads || 0) / max).toFixed(1)}%"><span class="bar-val">${fmtNum(h.total_reads)}</span></div></div>
      </div>`).join("")
    : `<div class="empty">暂无热度数据</div>`;
}

async function renderTrend() {
  const d = await api("trend", { top: 30 });
  const box = document.getElementById("trendBox");
  document.getElementById("trendDate").textContent = d.available ? `${d.prev_date} → ${d.now_date} (${d.summary.days_diff}天)` : "";
  if (!d.available) {
    box.innerHTML = `<div class="empty">${esc(d.hint || "趋势对比需至少两天的快照")}</div>`;
    return;
  }
  const row = (t, cls, mark) => `<div class="t-item"><span class="t-name lnk" data-bid="${esc(t.book_id || "")}">${esc(t.title)}</span><span class="t-delta ${cls}">${mark}</span></div>`;
  const topMoved = (d.moved || []).filter(m => m.daily_reads_delta > 0).slice(0, 8);
  box.innerHTML =
    (topMoved.length ? `<div class="t-sep">日增量 Top ${topMoved.length}</div>` + topMoved.map(t => row(t, "new", `+${fmtNum(t.daily_reads_delta)}/日`)).join("") : "") +
    (d.entered.length ? `<div class="t-sep">新上榜 ${d.entered.length}</div>` + d.entered.slice(0, 6).map(t => row(t, "new", "NEW")).join("") : "") +
    (d.dropped.length ? `<div class="t-sep">掉出榜 ${d.dropped.length}</div>` + d.dropped.slice(0, 4).map(t => row(t, "dn", "OUT")).join("") : "") +
    (!topMoved.length && !d.entered.length && !d.dropped.length ? `<div class="empty">两日榜单无进出变化</div>` : "");
}

function renderCandidates() {
  const box = document.getElementById("candBox");
  const n = document.getElementById("candN");
  n.hidden = !candidates.length;
  n.textContent = candidates.length;
  if (!candidates.length) {
    box.innerHTML = `<div class="empty">还没有收藏，翻到心动的点 ☆</div>`;
    return;
  }
  const missing = candidates.filter(bid => !(window._candIndex || {})[bid]);
  missing.forEach(async bid => {
    try {
      const d = await fetch(`/api/book?book_id=${encodeURIComponent(bid)}`).then(r => r.json());
      if (d.available) { (window._candIndex ||= {})[bid] = d.item; renderCandidates(); }
    } catch (e) { /* 忽略 */ }
  });
  box.innerHTML = candidates.map(bid => {
    const meta = window._candIndex?.[bid] || {};
    return `<div class="c-item"><span class="c-name lnk" data-bid="${esc(bid)}">${esc(meta.title || bid)}</span><button class="c-x" data-bid="${esc(bid)}">✕</button></div>`;
  }).join("");
}

async function syncDates() {
  try {
    const d = await api("dates");
    const sel = document.getElementById("dateQuickSel");
    const dates = d.dates || [];
    sel.innerHTML = `<option value="">最新 (${esc(dates[0] || "—")})</option>` +
      dates.map(dt => `<option value="${esc(dt)}">${esc(dt)}</option>`).join("");
    if (state.date && dates.includes(state.date)) {
      sel.value = state.date;
    } else if (!state.date && dates.length) {
      document.getElementById("dateInput").value = dates[0];
    }
    if (!state.startDate && dates.length) {
      state.startDate = dates[dates.length - 1];
      state.endDate = dates[0];
      document.getElementById("startDateInput").value = state.startDate;
      document.getElementById("endDateInput").value = state.endDate;
    }
  } catch (e) { /* 忽略 */ }
}

async function refresh() {
  await syncDates();
  await Promise.all([renderGrid(), renderHeat(), renderTrend()]);
}

/* ── 抽屉 ── */
const drawer = document.getElementById("drawer");
const drawerMask = document.getElementById("drawerMask");
function openDrawer(panel) {
  switchPanel(panel);
  drawer.hidden = false; drawerMask.hidden = false;
  document.querySelectorAll(".dbtn").forEach(b => b.classList.toggle("on", b.dataset.p === panel));
}
function closeDrawer() {
  drawer.hidden = true; drawerMask.hidden = true;
  document.querySelectorAll(".dbtn").forEach(b => b.classList.remove("on"));
}
function switchPanel(p) {
  document.querySelectorAll(".d-tabs button").forEach(b => b.classList.toggle("on", b.dataset.p === p));
  document.querySelectorAll(".d-panel").forEach(el => el.hidden = el.id !== "p-" + p);
}
document.querySelectorAll(".dbtn").forEach(b => b.addEventListener("click", () => {
  if (!drawer.hidden && b.classList.contains("on")) closeDrawer();
  else openDrawer(b.dataset.p);
}));
document.querySelectorAll(".d-tabs button").forEach(b => b.addEventListener("click", () => switchPanel(b.dataset.p)));
document.getElementById("dClose").addEventListener("click", closeDrawer);
drawerMask.addEventListener("click", closeDrawer);

/* ── 收藏 ── */
function toggleStar(bid) {
  const i = candidates.indexOf(bid);
  if (i >= 0) candidates.splice(i, 1); else candidates.push(bid);
  localStorage.setItem(CAND_KEY, JSON.stringify(candidates));
  document.querySelectorAll(`.bcard[data-bid="${bid}"]`).forEach(c => {
    const on = candidates.includes(bid);
    c.classList.toggle("starred", on);
    const s = c.querySelector(".star");
    s.classList.toggle("on", on);
    s.textContent = on ? "★" : "☆";
  });
  renderCandidates();
}

/* ── 单本详情弹窗（含历史日增量表） ── */
const mask = document.getElementById("modalMask");
async function openBook(bid, platform) {
  if (!bid) return;
  const plat = platform || (state.platform === "all" ? "" : state.platform);
  try {
    const d = await fetch(`/api/book?book_id=${encodeURIComponent(bid)}&platform=${encodeURIComponent(plat)}&max_works=${state.maxWorks}`).then(r => r.json());
    if (!d.available) return;
    const m = d.item;
    document.getElementById("mTitle").textContent = m.title || "未知";
    document.getElementById("mCover").innerHTML = coverHTML(m, "lg");
    document.getElementById("mMeta").innerHTML =
      `<span><b>${esc(m.author || "—")}</b></span>` +
      `<span>${authorBadgeHTML(m)}</span>` +
      (m.author_badge ? `<span>${esc(m.author_badge)}</span>` : "") +
      (m.author_works_count >= 0 ? `<span>作品 <b>${m.author_works_count}</b> 本</span>` : "") +
      (m.author_fans_count >= 0 ? `<span>粉丝 <b>${fmtNum(m.author_fans_count)}</b></span>` : "") +
      `<span>${esc(m.category || "—")}</span>` +
      `<span>${esc(m.metric_label || "在读")} <b>${fmtNum(m.reads)}</b></span>` +
      (m.read_count ? `<span>累计阅读 <b>${fmtNum(m.read_count)}</b></span>` : "") +
      (m.word_count ? `<span>字数 <b>${(m.word_count / 10000).toFixed(1)}万</b></span>` : "") +
      (m.rating !== null && m.rating !== undefined ? `<span>评分 <b>${Number(m.rating).toFixed(1)}</b></span>` : "") +
      (m.status ? `<span>${esc(m.status)}</span>` : "") +
      (m.rank_pos ? `<span>名次 #${m.rank_pos}</span>` : "");

    const tagsEl = document.getElementById("mTags");
    tagsEl.innerHTML = (m.tags || []).length
      ? m.tags.map(t => `<span class="badge tag-chip">#${esc(t)}</span>`).join("")
      : `<span class="m-tag-empty">标签将在详情页采集后补全</span>`;

    const intro = (m.intro || "").trim();
    const mi = document.getElementById("mIntro");
    mi.textContent = intro || "（暂未收录简介）";
    mi.classList.toggle("empty", !intro);

    const hist = m.history || [];
    const mh = document.getElementById("mHistory");
    mh.innerHTML = hist.length
      ? `<div class="mh-title">历史追踪记录（共 ${hist.length} 条）</div>
         <table class="history-table">
           <thead><tr><th>日期</th><th>榜单</th><th>名次</th><th>指标值</th><th>日增量</th><th>追更</th></tr></thead>
           <tbody>${hist.slice().reverse().map(h => `<tr>
             <td>${esc(h.date)}</td>
             <td>${h.rank_type === "new" ? "新书榜" : h.rank_type}</td>
             <td>#${h.rank_pos || "—"}</td>
             <td>${fmtNum(h.reads)}</td>
             <td>${h.daily_reads_delta !== null && h.daily_reads_delta !== undefined ? (h.daily_reads_delta >= 0 ? "+" : "") + fmtNum(h.daily_reads_delta) : "基线"}</td>
             <td>${h.follow_count !== null && h.follow_count !== undefined ? fmtNum(h.follow_count) : "—"}</td>
           </tr>`).join("")}</tbody>
         </table>`
      : "";

    document.getElementById("mFoot").innerHTML =
      (m.url ? `<a href="${esc(m.url)}" target="_blank" rel="noopener">打开原书主页 ↗</a>` : "") +
      `<span>${esc(m.platform)} · book_id: ${esc(m.book_id || bid)}</span>`;
    mask.hidden = false;
  } catch (e) { /* 静默 */ }
}

/* ── 顶栏与过滤事件 ── */
document.getElementById("platformSel").addEventListener("change", e => {
  state.platform = e.target.value;
  state.category = "";
  updatePlatformUI();
  refresh();
});

function updatePlatformUI() {
  const isAll = state.platform === "all";
  const readBtn = document.querySelector('#segRank button[data-v="read"]');
  if (readBtn) {
    readBtn.disabled = isAll;
    readBtn.title = isAll ? "全部平台模式下仅展示新书榜" : "七猫对应大热榜";
    readBtn.textContent = state.platform === "qimao" ? "大热榜" : "阅读榜";
  }
  if (isAll) {
    state.rank = "new";
    document.querySelectorAll("#segRank button").forEach(x => x.classList.toggle("on", x.dataset.v === "new"));
  }
  const metric = state.platform === "qimao" ? "热度" : state.platform === "fanqie" ? "在读" : "指标";
  document.querySelectorAll('#chips .chip[data-f="min_reads"]').forEach(ch => {
    ch.textContent = ch.dataset.v === "10000" ? `≥1万${metric}` : `≥5万${metric}`;
  });
}
document.getElementById("segChannel").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  document.querySelectorAll("#segChannel button").forEach(x => x.classList.remove("on"));
  b.classList.add("on"); state.channel = b.dataset.v;
  state.category = ""; document.getElementById("catSel").value = "";
  refresh();
});
document.getElementById("segRank").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  document.querySelectorAll("#segRank button").forEach(x => x.classList.remove("on"));
  b.classList.add("on"); state.rank = b.dataset.v;
  refresh();
});
document.getElementById("segDateMode").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  document.querySelectorAll("#segDateMode button").forEach(x => x.classList.remove("on"));
  b.classList.add("on"); state.dateMode = b.dataset.v;
  document.getElementById("dayPickerWrap").hidden = state.dateMode !== "day";
  document.getElementById("rangePickerWrap").hidden = state.dateMode !== "range";
  renderGrid();
});
document.getElementById("dateQuickSel").addEventListener("change", e => {
  state.date = e.target.value;
  if (state.date) document.getElementById("dateInput").value = state.date;
  renderGrid(); renderHeat(); renderTrend();
});
document.getElementById("dateInput").addEventListener("change", e => {
  state.date = e.target.value;
  document.getElementById("dateQuickSel").value = state.date;
  renderGrid(); renderHeat(); renderTrend();
});
document.getElementById("startDateInput").addEventListener("change", e => {
  state.startDate = e.target.value; renderGrid(); renderHeat();
});
document.getElementById("endDateInput").addEventListener("change", e => {
  state.endDate = e.target.value; renderGrid(); renderHeat();
});
document.getElementById("segSort").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  document.querySelectorAll("#segSort button").forEach(x => x.classList.remove("on"));
  b.classList.add("on"); state.sort = b.dataset.v; renderGrid();
});
document.getElementById("searchBox").addEventListener("input", e => {
  state.q = e.target.value.trim(); renderGrid();
});
document.getElementById("catSel").addEventListener("change", e => {
  state.category = e.target.value; renderGrid(); renderHeat();
});
document.getElementById("maxWorksSel").addEventListener("change", e => {
  state.maxWorks = Number(e.target.value) || 2;
  renderGrid();
});
document.getElementById("exportBtn").addEventListener("click", () => {
  window.location.href = `/api/export?${buildQueryParams({ top: "1000" })}`;
});
document.getElementById("chips").addEventListener("click", e => {
  const b = e.target.closest(".chip"); if (!b) return;
  const f = b.dataset.f;
  const on = b.classList.toggle("on");
  if (f === "exclude_est") {
    state.excludeEstablished = on;
    renderGrid();
    return;
  }
  if (f === "status") state.status = on ? b.dataset.v : "";
  if (f === "min_reads") state.min_reads = on ? Number(b.dataset.v) : 0;
  document.querySelectorAll(`#chips .chip[data-f="${f}"]`).forEach(x => { if (x !== b) x.classList.remove("on"); });
  renderGrid();
});

document.addEventListener("click", ev => {
  const t = ev.target.closest(".lnk");
  if (t) { openBook(t.dataset.bid, t.dataset.platform || ""); return; }
  const s = ev.target.closest(".star");
  if (s) { toggleStar(s.dataset.bid); return; }
  const x = ev.target.closest(".c-x");
  if (x) { toggleStar(x.dataset.bid); return; }
  const tc = ev.target.closest(".badge.tag-chip");
  if (tc && tc.dataset.tag) {
    state.tag = state.tag === tc.dataset.tag ? "" : tc.dataset.tag;
    renderGrid();
    return;
  }
  const br = ev.target.closest(".bar-row");
  if (br) {
    const cat = state.category === br.dataset.cat ? "" : br.dataset.cat;
    state.category = cat;
    document.getElementById("catSel").value = cat;
    renderGrid(); renderHeat(); closeDrawer(); return;
  }
  const cn = ev.target.closest(".cn-chip");
  if (cn) {
    const el = document.getElementById(cn.dataset.target);
    if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
    return;
  }
  const fc = ev.target.closest(".fchip");
  if (fc) {
    const k = fc.dataset.clear;
    state[k] = k === "min_reads" ? 0 : "";
    document.querySelectorAll(`#chips .chip[data-f="${k}"]`).forEach(x => x.classList.remove("on"));
    if (k === "category") document.getElementById("catSel").value = "";
    if (k === "q") document.getElementById("searchBox").value = "";
    renderGrid(); if (k === "category") renderHeat();
    return;
  }
  if (ev.target === mask || ev.target.id === "mClose") mask.hidden = true;
});

document.addEventListener("keydown", e => {
  if (e.key === "Escape") {
    mask.hidden = true;
    scrapeMask.hidden = true;
    if (!drawer.hidden) closeDrawer();
  }
});

/* ── 扫榜 / 补全 弹窗与任务控制 ── */
const scrapeMask = document.getElementById("scrapeMask");
const scrapeProgress = document.getElementById("scrapeProgress");
const scrapeLogs = document.getElementById("scrapeLogs");
const scrapeRunBtn = document.getElementById("scrapeRun");
const scrapeStopBtn = document.getElementById("scrapeStop");
const enrichRunBtn = document.getElementById("enrichRun");
let _jobPoll = null;
let _activeJob = "";

document.getElementById("scrapeBtn").addEventListener("click", () => {
  const dt = document.getElementById("scrapeDate");
  if (!dt.value) dt.value = new Date().toISOString().slice(0, 10);
  document.getElementById("scrapePlatform").value = state.platform;
  scrapeMask.hidden = false;
});
document.getElementById("scrapeClose").addEventListener("click", () => scrapeMask.hidden = true);
scrapeMask.addEventListener("click", e => { if (e.target === scrapeMask) scrapeMask.hidden = true; });

scrapeStopBtn.addEventListener("click", async () => {
  if (!_activeJob) return;
  scrapeStopBtn.disabled = true;
  scrapeStopBtn.textContent = "停止中…";
  try { await fetch(`/api/${_activeJob}/stop`, { method: "POST" }); } catch (e) { /* 忽略 */ }
});

function setJobRunning(kind) {
  _activeJob = kind;
  const isScrape = kind === "scrape";
  scrapeRunBtn.disabled = true;
  enrichRunBtn.disabled = true;
  scrapeRunBtn.textContent = isScrape ? "采集中…" : "🚀 开始采集";
  enrichRunBtn.textContent = isScrape ? "🧩 开始补全详情 / 作者" : "补全中…";
  scrapeStopBtn.hidden = false;
  scrapeStopBtn.disabled = false;
  scrapeStopBtn.textContent = "⏹ 停止";
  document.getElementById("scrapeOpts").style.opacity = "0.5";
  document.getElementById("scrapeOpts").style.pointerEvents = "none";
  document.querySelector(".enrich-opts").style.opacity = "0.5";
  document.querySelector(".enrich-opts").style.pointerEvents = "none";
  scrapeProgress.hidden = false;
  scrapeLogs.innerHTML = "";
}

function resetJobButtons() {
  _activeJob = "";
  scrapeRunBtn.disabled = false;
  enrichRunBtn.disabled = false;
  scrapeRunBtn.textContent = "🚀 开始采集";
  enrichRunBtn.textContent = "🧩 开始补全详情 / 作者";
  scrapeStopBtn.hidden = true;
  scrapeStopBtn.disabled = false;
  document.getElementById("scrapeOpts").style.opacity = "1";
  document.getElementById("scrapeOpts").style.pointerEvents = "";
  document.querySelector(".enrich-opts").style.opacity = "1";
  document.querySelector(".enrich-opts").style.pointerEvents = "";
}

async function startJob(kind, payload) {
  if (_activeJob) return;
  setJobRunning(kind);
  try {
    const r = await fetch(`/api/${kind}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const d = await r.json();
    if (!r.ok) {
      scrapeLogs.innerHTML = `<div class="scrape-err">${esc(d.error || "启动失败")}</div>`;
      resetJobButtons();
      return;
    }
  } catch (e) {
    scrapeLogs.innerHTML = `<div class="scrape-err">请求失败: ${esc(e.message)}</div>`;
    resetJobButtons();
    return;
  }

  let lastCount = 0;
  let serverLogCount = 0;
  _jobPoll = setInterval(async () => {
    try {
      const d = await fetch(`/api/${kind}/status`).then(r => r.json());
      const logs = d.logs || [];
      if (d.log_count < serverLogCount) {
        scrapeLogs.innerHTML = "";
        lastCount = 0;
      }
      serverLogCount = d.log_count;
      const offset = Math.max(0, lastCount - (serverLogCount - logs.length));
      const newLogs = logs.slice(offset);
      if (newLogs.length) {
        for (const msg of newLogs) {
          const div = document.createElement("div");
          div.textContent = msg;
          div.className = msg.includes("✗") ? "scrape-log-err" : msg.includes("✓") ? "scrape-log-ok" : "scrape-log-line";
          scrapeLogs.appendChild(div);
        }
        scrapeLogs.scrollTop = scrapeLogs.scrollHeight;
      }
      lastCount = d.log_count;

      const fill = document.getElementById("scrapeProgressFill");
      const p = d.progress || {};
      const pctText = document.getElementById("scrapePct");
      if (d.running) {
        if (p.total_cats > 0 && p.done_cats > 0) {
          const pct = Math.round((p.done_cats / p.total_cats) * 100);
          fill.style.width = pct + "%";
          fill.classList.remove("indeterminate");
          if (pctText) pctText.textContent = pct + "%" + (p.total_books ? ` · ${p.total_books} 本` : "");
        } else {
          fill.style.width = "100%";
          fill.classList.add("indeterminate");
          if (pctText) pctText.textContent = "";
        }
      } else {
        fill.classList.remove("indeterminate");
        fill.style.width = "100%";
        if (pctText) pctText.textContent = "完成";
        clearInterval(_jobPoll);
        _jobPoll = null;
        resetJobButtons();
        if (d.error) {
          scrapeLogs.appendChild(Object.assign(document.createElement("div"), { textContent: "✗ " + d.error, className: "scrape-log-err" }));
        } else {
          setTimeout(() => { refresh(); scrapeMask.hidden = true; }, 1400);
        }
      }
    } catch (e) { /* 忽略轮询错误 */ }
  }, 1200);
}

scrapeRunBtn.addEventListener("click", () => startJob("scrape", {
  platform: document.getElementById("scrapePlatform").value,
  gender: document.getElementById("scrapeGender").value,
  rank: document.getElementById("scrapeRank").value,
  date: document.getElementById("scrapeDate").value,
  limit: Number(document.getElementById("scrapeLimit").value),
  sleep: Number(document.getElementById("scrapeSleep").value),
}));

enrichRunBtn.addEventListener("click", () => startJob("enrich", {
  platform: document.getElementById("scrapePlatform").value,
  date: document.getElementById("scrapeDate").value,
  channel: document.getElementById("scrapeGender").value,
  rank: document.getElementById("scrapeRank").value,
  max_books: Number(document.getElementById("enrichLimit").value),
  refresh_days: Number(document.getElementById("enrichRefresh").value),
  force: document.getElementById("enrichForce").checked,
}));

/* 回到顶部与顶栏自适应 */
const toTop = document.getElementById("toTop");
window.addEventListener("scroll", () => toTop.classList.toggle("show", window.scrollY > 600), { passive: true });
toTop.addEventListener("click", () => window.scrollTo({ top: 0, behavior: "smooth" }));
const _topbar = document.querySelector(".topbar");
new ResizeObserver(() => document.documentElement.style.setProperty("--tbh", _topbar.offsetHeight + "px")).observe(_topbar);

/* 启动 */
(async () => {
  updatePlatformUI();
  renderCandidates();
  await refresh();
})();
