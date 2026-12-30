'use strict';
/* starstrata dashboard 前端。純原生 JavaScript，不經過建置。
 * 資料格式見 docs/DEVELOPMENT.md「Dashboard」；介面文字在 i18n.js，共用外殼在 shared/shell.js。 */

const UI = window.StrataUI;
const DATA_BASE = 'data/';
const PAGE_SIZE = 24;          // 新上榜與追蹤清單一開始與每次多顯示的筆數
const AUTO_LOAD_MAX = PAGE_SIZE * 4; // 捲到底自動載入到這個筆數為止，之後只用按鈕，頁尾才捲得到
const SKELETON_DELAY = 150;    // 載入超過這個毫秒數才顯示骨架，避免閃爍
const STALE_HOURS = 36;        // collected_at（收集完成時間）距今超過這個時數就提示資料過期；門檻要高於 24 小時加上排程延後，理由見 docs/DEVELOPMENT.md
const SEEN_MAX = 5000;         // 「上次造訪後新出現」最多記住的 repo 數

// 語言由 site_page.py 依 i18n.locale 寫入的 <html lang> 決定
const LOCALE = document.documentElement.lang.toLowerCase().startsWith('en') ? 'en' : 'zh-TW';
const DICT = window.I18N[LOCALE];
document.documentElement.lang = DICT['html.lang'];
const t = (key, vars = {}) => (DICT[key] ?? key).replace(/\{(\w+)\}/g, (_, n) => (vars[n] ?? ''));

class NotFound extends Error {}
const CACHE_TTL = 15 * 60 * 1000;
const dataCache = UI.createDataCache({
  ttlMs: CACHE_TTL,
  base: DATA_BASE,
  NotFound,
  // 目前清單的後續批次仍使用同一份 META，換頁時才讀取新資料。
  onInvalidate: refreshSearch,
});
function getData(path) {
  return dataCache.get(path.split('/').map(encodeURIComponent).join('/'));
}

const LANG_NAMES = { python: 'Python', typescript: 'TypeScript', javascript: 'JavaScript', java: 'Java', go: 'Go', rust: 'Rust' };
const PERIOD_ORDER = ['daily', 'weekly', 'monthly'];
const ROUTES = ['trending', 'new', 'daily', 'alerts', 'streaks', 'reports'];
const REPORT_KINDS = ['weekly', 'monthly'];
const TRACKED_SORTS = ['gain', 'total', 'recent'];
const THEMES = ['auto', 'light', 'dark'];
const langName = key => (key === 'all' ? t('filter.all') : LANG_NAMES[key] || key);
// Trending 的語言鍵是網址代號（python、jupyter-notebook），repo 的語言是 GitHub 名稱（Python、Jupyter Notebook）
const langSlug = name => name.toLowerCase().replace(/ /g, '-');
// 「期間・語言」榜名，例如「本週・Rust」「本月・全部語言」；language 為 null 表示總榜
const boardName = m => t('board', { period: t('period.' + m.period), lang: m.language == null ? t('summary.allLangs') : langName(m.language) });
const isMissing = (meta, period, lang) => (meta.run?.trending_missing || []).some(m => m.period === period && (m.language ?? 'all') === lang);

const $ = (s, r = document) => r.querySelector(s);
// 載入期間使用者改去搜尋時，不移動焦點，也不把搜尋框捲出畫面。
const searching = () => $('.search').contains(document.activeElement);
const focusView = el => { if (!searching()) el?.focus({ preventScroll: true }); };
const inView = el => { const r = el.getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight; };
const restoreScroll = y => { if (!searching()) window.scrollTo(0, y); };
const fmt = n => Number(n).toLocaleString('en-US');
const signed = n => (n > 0 ? '+' : '') + fmt(n);
const esc = UI.esc;
const splitName = full => { const i = full.indexOf('/'); return [full.slice(0, i), full.slice(i + 1)]; };
const repoHref = full => '#/repo/' + full.split('/').map(encodeURIComponent).join('/');
const nameHtml = full => { const [o, n] = splitName(full); return `<span class="own">${esc(o)}/</span>${esc(n)}`; };
const langHtml = lang => lang
  ? `<span class="lang"><i class="dot" style="--c:${UI.langColor(lang)}"></i>${esc(lang)}</span>`
  : `<span class="lang">${t('card.noLang')}</span>`;
function fmtTime(iso, tz, withDate) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-CA', { timeZone: tz, month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
    .formatToParts(new Date(iso)).map(p => [p.type, p.value]));
  return (withDate ? `${parts.month}-${parts.day} ` : '') + `${parts.hour}:${parts.minute}`;
}

const ICON = {
  star: '<svg class="icon" width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2.5l2.9 6.2 6.6.7-5 4.5 1.4 6.6L12 17.2l-5.9 3.3 1.4-6.6-5-4.5 6.6-.7z"/></svg>',
  back: '<svg class="icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19 12H5M12 19l-7-7 7-7"/></svg>',
  external: '<svg class="icon" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/></svg>',
  note: '<svg class="icon note-ic" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-5 4z"/><path d="M8 8h8M8 12h5"/></svg>',
  report: '<svg class="icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5M9 13h7M9 17h5"/></svg>',
  warn: '<svg class="icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3 2 20h20z"/><path d="M12 10v4M12 17.5v.01"/></svg>',
  github: '<svg class="icon" width="18" height="18" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M8 0c4.42 0 8 3.58 8 8a8.013 8.013 0 0 1-5.45 7.59c-.4.08-.55-.17-.55-.38 0-.27.01-1.13.01-2.2 0-.75-.25-1.23-.54-1.48 1.78-.2 3.65-.88 3.65-3.95 0-.88-.31-1.59-.82-2.15.08-.2.36-1.02-.08-2.12 0 0-.67-.22-2.2.82-.64-.18-1.32-.27-2-.27-.68 0-1.36.09-2 .27-1.53-1.03-2.2-.82-2.2-.82-.44 1.1-.16 1.92-.08 2.12-.51.56-.82 1.28-.82 2.15 0 3.06 1.86 3.75 3.64 3.95-.23.2-.44.55-.51 1.07-.46.21-1.61.55-2.33-.66-.15-.24-.6-.83-1.23-.82-.67.01-.27.38.01.53.34.19.73.9.82 1.13.16.45.68 1.31 2.69.94 0 .67.01 1.3.01 1.49 0 .21-.15.45-.55.38A7.995 7.995 0 0 1 0 8c0-4.42 3.58-8 8-8Z"/></svg>',
  auto: '<svg class="icon" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 1 0 18z" fill="currentColor" stroke="none"/></svg>',
  light: '<svg class="icon" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>',
  dark: '<svg class="icon" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M20.5 14.5A8.5 8.5 0 1 1 9.5 3.5a7 7 0 0 0 11 11z"/></svg>'
};

// 每筆歷史紀錄的 history.state 存 { id, from }；捲動位置、已載入筆數、點過的連結、
// 圖表期間存在 entryStore[id]，並寫進 sessionStorage，重新整理也能還原。
if ('scrollRestoration' in history) history.scrollRestoration = 'manual';
const STORE_KEY = 'starstrata-entries';
let entryStore = {};
try { entryStore = JSON.parse(sessionStorage.getItem(STORE_KEY) || '{}'); } catch (e) {}
const saveStore = () => { try { sessionStorage.setItem(STORE_KEY, JSON.stringify(entryStore)); } catch (e) {} };
const newId = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
const entry = () => (entryStore[history.state?.id] ||= {});
let lastScrollY = 0;
let currentRoute = null;
let prevEntryId = null;

function parseRoute(hash = location.hash) {
  const raw = hash.replace(/^#\/?/, '');
  const qi = raw.indexOf('?');
  const path = qi < 0 ? raw : raw.slice(0, qi);
  const q = new URLSearchParams(qi < 0 ? '' : raw.slice(qi + 1));
  if (path.startsWith('repo/')) {
    let full;
    try { full = path.slice(5).split('/').map(decodeURIComponent).join('/'); } catch (e) { full = path.slice(5); }
    return { name: 'repo', full, hash };
  }
  const rm = /^reports\/(weekly|monthly)\/([0-9A-Za-z-]+)$/.exec(path);
  if (rm) return { name: 'report', kind: rm[1], period: rm[2], hash };
  if (path === 'reports') return { name: 'reports', kind: REPORT_KINDS.includes(q.get('kind')) ? q.get('kind') : 'all', hash };
  if (path === 'tracked') return { name: 'tracked', lang: q.get('lang') || 'all', sort: TRACKED_SORTS.includes(q.get('sort')) ? q.get('sort') : 'gain', topic: q.get('topic') || 'all', hash };
  return {
    name: ROUTES.includes(path) ? path : 'trending',
    lang: q.get('lang') || 'all',
    period: q.get('period') || 'daily',
    sort: q.get('sort') === 'stars' ? 'stars' : 'rank',
    topic: q.get('topic') || 'all',
    hash
  };
}
function trendingHash(r) {
  const q = new URLSearchParams();
  if (r.lang !== 'all') q.set('lang', r.lang);
  if (r.period !== 'daily') q.set('period', r.period);
  if (r.sort !== 'rank') q.set('sort', r.sort);
  if (r.topic !== 'all') q.set('topic', r.topic);
  const s = q.toString();
  return '#/trending' + (s ? '?' + s : '');
}
function trackedHash(r) {
  const q = new URLSearchParams();
  if (r.lang !== 'all') q.set('lang', r.lang);
  if (r.sort !== 'gain') q.set('sort', r.sort);
  if (r.topic !== 'all') q.set('topic', r.topic);
  const s = q.toString();
  return '#/tracked' + (s ? '?' + s : '');
}
function filterOnlyHash(base, r) {
  const q = new URLSearchParams();
  if (r.lang !== 'all') q.set('lang', r.lang);
  if (r.topic !== 'all') q.set('topic', r.topic);
  const s = q.toString();
  return base + (s ? '?' + s : '');
}
const newHash = r => filterOnlyHash('#/new', r);
const dailyHash = r => filterOnlyHash('#/daily', r);
const routeHash = r => (r.name === 'tracked' ? trackedHash : r.name === 'new' ? newHash : r.name === 'daily' ? dailyHash : trendingHash)(r);

function routeLabel(r) {
  if (r.name === 'repo') return r.full;
  if (r.name === 'report') return t('reports.title.' + r.kind, { period: r.period });
  if (r.name === 'reports' && r.kind !== 'all') return LOCALE === 'en' ? `${t('route.reports')} (${t('reports.kind.' + r.kind)})` : `${t('route.reports')}（${t('reports.kind.' + r.kind)}）`;
  if (r.name === 'tracked') {
    const parts = [];
    if (r.lang !== 'all') parts.push(langName(r.lang));
    if (r.sort !== 'gain') parts.push(t('sort.' + r.sort));
    if (r.topic !== 'all') parts.push('#' + r.topic);
    if (parts.length) return LOCALE === 'en' ? `${t('route.tracked')} (${parts.join(' · ')})` : `${t('route.tracked')}（${parts.join('・')}）`;
  }
  if (r.name === 'trending') {
    const parts = [];
    if (r.lang !== 'all' || r.period !== 'daily') parts.push(r.lang === 'all' ? t('summary.allLangs') : langName(r.lang), t('period.' + r.period));
    if (r.sort === 'stars') parts.push(t('sort.stars'));
    if (r.topic !== 'all') parts.push('#' + r.topic);
    if (parts.length) return LOCALE === 'en' ? `Trending (${parts.join(' · ')})` : `Trending（${parts.join('・')}）`;
  }
  if (r.name === 'new' || r.name === 'daily') {
    const parts = [];
    if (r.lang !== 'all') parts.push(langName(r.lang));
    if (r.topic !== 'all') parts.push('#' + r.topic);
    if (parts.length) return LOCALE === 'en' ? `${t('route.' + r.name)} (${parts.join(' · ')})` : `${t('route.' + r.name)}（${parts.join('・')}）`;
  }
  return t('route.' + r.name);
}

const SEEN_KEY = 'starstrata-seen';
function readSeen() {
  let raw;
  try { raw = localStorage.getItem(SEEN_KEY); } catch { return null; }
  try {
    const v = JSON.parse(raw || '{}');
    if (v && typeof v === 'object' && !Array.isArray(v)) {
      for (const name of Object.keys(v)) if (typeof v[name] !== 'string') delete v[name];
      return v;
    }
  } catch {}
  return {};
}
const prevSeen = new Set(Object.keys(readSeen() || {}));
function isUnseen(name) {
  return prevSeen.size > 0 && !prevSeen.has(name);
}
function recordSeen(names, date) {
  // 圓點以開頁時的紀錄為準，寫入前重新合併其他分頁看過的項目。
  const seenStore = readSeen();
  if (!seenStore) return;
  for (const n of names) if (!seenStore[n] || seenStore[n] < date) seenStore[n] = date;
  const keys = Object.keys(seenStore);
  if (keys.length > SEEN_MAX) keys.sort((a, b) => seenStore[a].localeCompare(seenStore[b])).slice(0, keys.length - SEEN_MAX).forEach(k => delete seenStore[k]);
  try { localStorage.setItem(SEEN_KEY, JSON.stringify(seenStore)); } catch (e) {}
}

let META = null;

function renderHeaderAndNotice(meta) {
  const tz = meta.timezone || 'Asia/Taipei';
  $('#hdrDate').textContent = meta.data_date || '—';
  if (meta.data_date) $('#hdrDate').setAttribute('datetime', meta.data_date);
  const sep = `<span class="upd-sep" aria-hidden="true">${LOCALE === 'en' ? ' · ' : '・'}</span>`;
  $('#hdrUpd').innerHTML = meta.collected_at ? sep + esc(t('hdr.updated', { time: fmtTime(meta.collected_at, tz) })) : '';
  const msgs = [];
  // 新鮮度看 collected_at；generated_at 只是建置網站的時間，收集失敗時仍會是新的
  if (meta.collected_at && Date.now() - Date.parse(meta.collected_at) > STALE_HOURS * 3600e3)
    msgs.push(t('notice.stale', { time: fmtTime(meta.collected_at, tz, true) }));
  const run = meta.run;
  if (run?.incomplete) msgs.push(t('notice.incomplete', { date: meta.data_date }));
  if (run?.trending_missing?.length)
    msgs.push(t('notice.missing', { date: meta.data_date, list: run.trending_missing.map(boardName).join(LOCALE === 'en' ? ', ' : '、') }));
  if (run && run.search_ok === false) msgs.push(t('notice.search', { date: meta.data_date }));
  if (run?.repos_missing > 0) msgs.push(t(run.repos_missing === 1 ? 'notice.reposOne' : 'notice.repos', { date: meta.data_date, n: fmt(run.repos_missing) }));
  const n = $('#notice');
  n.hidden = !msgs.length;
  n.innerHTML = msgs.length ? `${ICON.warn}<div>${msgs.map(esc).join('<br>')}</div>` : '';
}

function kpisHtml(meta) {
  const labels = ['kpi.hot', 'kpi.new', 'kpi.top', 'kpi.tracked'];
  if (meta === undefined) {
    return `<dl class="kpis" id="kpis" aria-label="${t('kpis.label')}">${labels.map(k => `<div class="kpi"><dt>${t(k)}</dt><dd><span class="sk h24 w50"></span><span class="sr">${t('kpi.loading')}</span></dd></div>`).join('')}</dl>`;
  }
  if (meta === null) {
    return `<dl class="kpis" id="kpis" aria-label="${t('kpis.label')}">${labels.map(k => `<div class="kpi"><dt>${t(k)}</dt><dd class="none">—<span class="sr">${t('kpi.unavailable')}</span></dd></div>`).join('')}</dl>`;
  }
  const first = meta.is_first_day, hot = meta.hot_count, top = meta.top_gainer;
  const fd = `<dd class="none">${t('kpi.firstDay')}</dd>`;
  const topDd = first ? fd : (top
    ? `<dd class="acc"><a class="kpi-link" href="#/daily">${signed(top.delta)}<small class="kpi-sub">${esc(top.full_name)}</small><span class="sr">${t('kpi.topLink')}</span></a></dd>`
    : `<dd class="none"><a class="kpi-link" href="#/daily">—<span class="sr">${t('kpi.topLink')}</span></a></dd>`);
  return `<dl class="kpis" id="kpis" aria-label="${t('kpis.label')}">
    <div class="kpi"><dt>${t('kpi.hot')}</dt>${first ? fd : `<dd class="${hot ? 'hot' : ''}"><a class="kpi-link" href="#/alerts">${hot ? '▲ ' : ''}${fmt(hot)}<span class="sr">${t('kpi.hotLink')}</span></a></dd>`}</div>
    <div class="kpi"><dt>${t('kpi.new')}</dt>${first ? fd : `<dd class="acc"><a class="kpi-link" href="#/new">${fmt(meta.new_count)}<span class="sr">${t('kpi.newLink')}</span></a></dd>`}</div>
    <div class="kpi"><dt>${t('kpi.top')}</dt>${topDd}</div>
    <div class="kpi"><dt>${t('kpi.tracked')}</dt><dd><a class="kpi-link" href="#/tracked">${fmt(meta.tracked_count)}<span class="sr">${t('kpi.trackedLink')}</span></a></dd></div>
  </dl>`;
}

// 手機版收合時顯示的分頁數
const TABS_SHOWN = 3;
const CARET = '<span class="caret" aria-hidden="true">▾</span>';
let tabsOpen = false, tabsRoute = null;
function renderTabs(route, meta) {
  const items = [
    ['trending', ''],
    ['alerts', meta && meta.hot_count ? `<span class="badge hot">${fmt(meta.hot_count)}<span class="sr">${t(meta.hot_count === 1 ? 'badge.alertsOne' : 'badge.alerts')}</span></span>` : ''],
    ['streaks', ''],
    ['new', meta && !meta.is_first_day && meta.new_count ? `<span class="badge">${fmt(meta.new_count)}<span class="sr">${t(meta.new_count === 1 ? 'badge.itemsOne' : 'badge.items')}</span></span>` : ''],
    ['daily', ''],
    ['tracked', ''],
    ['reports', meta && meta.reports_new ? `<span class="badge new">${t('reports.newBadge')}<span class="sr">${esc(t('reports.newSr', { n: meta.reports_new }))}</span></span>` : '']
  ];
  const isCur = k => route.name === k || (k === 'reports' && route.name === 'report');
  const tab = ([k, extra], i) =>
    `<a class="tab${i < TABS_SHOWN ? '' : ' tab-extra'}" href="#/${k}"${isCur(k) ? ' aria-current="page"' : ''}>${t('route.' + k)}${extra}</a>`;
  if (route.name !== tabsRoute) { tabsRoute = route.name; tabsOpen = false; }
  const rest = items.slice(TABS_SHOWN), cur = rest.find(([k]) => isCur(k));
  // 收合時看不到目前頁與報告的「新」徽章，寫在按鈕上
  const more = `<button type="button" class="tab tabs-more${cur ? ' is-on' : ''}" data-tabs-more aria-expanded="${tabsOpen}" aria-controls="tabs">${cur ? `<span class="sr">${t('tabs.moreSr')}</span>${t('route.' + cur[0])}` : t('tabs.more') + rest.find(([k]) => k === 'reports')[1]}${CARET}</button>`;
  const nav = $('#tabs');
  nav.classList.toggle('open', tabsOpen);
  nav.innerHTML = items.slice(0, TABS_SHOWN).map(tab).join('') + more + rest.map((x, i) => tab(x, i + TABS_SHOWN)).join('');
}

function rankChange(it) {
  const prevDate = META?.trending_prev_date;
  if (!prevDate || !('prev_rank' in it)) return '';
  const d = prevDate.slice(5);
  if (it.prev_rank === null) {
    if (it.is_new) return ''; // 已經有「新上榜」標記
    return `<span class="rk-chg in" title="${esc(t('card.inSr', { date: d }))}"><span aria-hidden="true">${t('card.in')}</span><span class="sr">${esc(t('card.inSr', { date: d }))}</span></span>`;
  }
  const diff = it.prev_rank - it.rank;
  if (diff === 0) return `<span class="sr">${esc(t('card.sameSr', { date: d }))}</span>`;
  const up = diff > 0, n = Math.abs(diff);
  const sr = t(up ? 'card.upSr' : 'card.downSr', { n, date: d });
  return `<span class="rk-chg ${up ? 'up' : 'down'}" title="${esc(sr)}" aria-hidden="true">${t(up ? 'card.up' : 'card.down', { n })}</span><span class="sr">${esc(sr)}</span>`;
}

function sparkHtml(vals) {
  if (!Array.isArray(vals)) return '';
  const nums = vals.filter(v => v !== null);
  if (!nums.length) return `<span class="sr">${t('card.sparkNone')}</span>`;
  // star 減少時日增為負，下緣取最小值，走勢線不會超出圖框
  const W = 72, H = 22, P = 3, max = Math.max(...nums, 1), min = Math.min(...nums, 0);
  const sum = nums.reduce((a, b) => a + b, 0);
  const x = i => P + i * (W - 2 * P) / (vals.length - 1), y = v => H - P - (v - min) / (max - min) * (H - 2 * P);
  let d = '', pen = false, lastI = -1;
  vals.forEach((v, i) => {
    if (v === null) { pen = false; return; }
    d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`; pen = true; lastI = i;
  });
  const dots = vals.map((v, i) => {
    const isolated = v !== null && (i === 0 || vals[i - 1] === null) && (i === vals.length - 1 || vals[i + 1] === null);
    return (isolated || i === lastI) && v !== null ? `<circle class="sp-d" cx="${x(i).toFixed(1)}" cy="${y(v).toFixed(1)}" r="${i === lastI ? 2.5 : 1.5}"/>` : '';
  }).join('');
  return `<svg class="spark" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" aria-hidden="true"><line class="sp-b" x1="${P}" x2="${W - P}" y1="${y(0).toFixed(1)}" y2="${y(0).toFixed(1)}"/><path class="sp-l" d="${d}"/>${dots}</svg><span class="sr">${esc(t(sum === 1 ? 'card.sparkOne' : 'card.spark', { n: fmt(sum) }))}</span>`;
}

const trLang = () => META?.translation_lang || null;
// 只有顯示譯文時才標「AI 翻譯」，與介面語言無關；meta.translation_lang 為 null 時只顯示原文
const isTranslated = it => !!(trLang() && !it.tr_native && it.description_tr);
const descText = it => (isTranslated(it) ? it.description_tr : it.description);
function trLangName() {
  try { return new Intl.DisplayNames([DICT['html.lang']], { type: 'language' }).of(trLang()); } catch (e) { return trLang(); }
}

function cardHtml(it, opts = {}) {
  const flags = (it.is_hot ? `<span class="flag hot">${t('card.hot')}</span>` : '') + (it.is_new && opts.showNew !== false ? `<span class="flag new">${t('card.new')}</span>` : '');
  const text = descText(it);
  const desc = text ? `<p class="desc"${isTranslated(it) ? ` lang="${esc(trLang())}"` : ''}>${esc(text)}</p>` : `<p class="desc none">${t('card.noDesc')}</p>`;
  const translated = isTranslated(it);
  const aiLabel = `${t('card.ai')}${LOCALE === 'en' ? ' · ' : '・'}${t('card.original')}`;
  const ai = translated
    ? `<div class="c-foot"><button type="button" class="ai" aria-expanded="false" title="${esc(t('card.aiTitle', { lang: trLangName() }))}">${esc(aiLabel)}</button>
         <div class="pop" role="tooltip"><span class="pop-l">${t('card.original')}</span>${it.description ? esc(it.description) : `<span style="color:var(--muted)">${t('card.noOriginal')}</span>`}</div></div>`
    : '';
  const unseen = opts.markSeen && isUnseen(it.full_name);
  return `<li><article class="card">
    <div class="c-top">
      <span class="rk"><span class="rank"><span class="sr">${esc(t('card.rank', { n: it.rank }))} </span><span aria-hidden="true">#${it.rank}</span></span>${opts.showChange ? rankChange(it) : ''}</span>
      ${langHtml(it.language)}
      ${it.stargazers == null ? '' : `<span class="total" title="${t('card.total')}">${ICON.star}<span class="sr">${t('card.total')} </span>${fmt(it.stargazers)}</span>`}
      ${flags ? `<span class="flags">${flags}</span>` : ''}
    </div>
    <div class="name-row">
      ${unseen ? `<span class="seen-dot" title="${t('card.seen')}"></span><span class="sr">${t('card.seen')}</span>` : ''}
      <h2 class="name"><a href="${repoHref(it.full_name)}">${nameHtml(it.full_name)}</a></h2>
      ${it.has_note ? `<span title="${t('card.note')}">${ICON.note}</span><span class="sr">${t('card.note')}</span>` : ''}
    </div>
    ${opts.created && it.created_at ? `<div class="created">${esc(t('card.created', { date: it.created_at }))}</div>` : ''}
    ${opts.firstSeen && it.first_seen ? `<div class="created">${esc(t('card.firstSeen', { date: it.first_seen }))}</div>` : ''}
    <div class="nums">${it.period_stars == null
      ? (opts.nullLabel ? `<span class="per src">${opts.nullLabel}</span>` : `<span class="delta">—</span><span class="per">${opts.unit}</span>`)
      : `<span class="delta${it.period_stars < 0 ? ' neg' : ''}">${signed(it.period_stars)}</span><span class="per">${opts.unit}</span>`}${sparkHtml(it.spark)}</div>
    ${desc}${ai}
  </article></li>`;
}

// kind：day1 | quiet | filter | error。pageTitle：整頁只有這個空狀態時用 h1，接在頁首卡後面時用 h2
function emptyHtml(kind, title, text, action = '', pageTitle = false) {
  const L = ['#5eead4', '#2dd4bf', '#14b8a6', '#0f766e'];
  let art;
  if (kind === 'error') {
    art = `<path d="M0 50 L58 47 L58 55 L0 58 Z" fill="${L[0]}"/><path d="M0 58 L58 55 L58 63 L0 66 Z" fill="${L[1]}"/><path d="M0 66 L58 63 L58 71 L0 73 Z" fill="${L[2]}"/><path d="M0 73 L58 71 L58 80 L0 80 Z" fill="${L[3]}"/>`
      + `<path d="M62 39 L120 36 L120 44 L62 47 Z" fill="${L[0]}"/><path d="M62 47 L120 44 L120 52 L62 55 Z" fill="${L[1]}"/><path d="M62 55 L120 52 L120 60 L62 63 Z" fill="${L[2]}"/><path d="M62 63 L120 60 L120 80 L62 80 Z" fill="${L[3]}"/>`
      + '<path d="M60 30 L57 52 L63 60 L59 80" stroke="#fbbf24" stroke-width="2" fill="none"/>';
  } else {
    const layers = kind === 'day1'
      ? `<path d="M0 62 L120 56 L120 64 L0 70 Z" fill="${L[0]}"/>`
      : `<path d="M0 50 L120 44 L120 52 L0 58 Z" fill="${L[0]}"/><path d="M0 58 L120 52 L120 60 L0 66 Z" fill="${L[1]}"/><path d="M0 66 L120 60 L120 68 L0 73 Z" fill="${L[2]}"/><path d="M0 73 L120 68 L120 80 L0 80 Z" fill="${L[3]}"/>`;
    const star = kind === 'filter'
      ? '<circle cx="92" cy="20" r="3" fill="#fbbf24"/><circle cx="70" cy="30" r="1.5" fill="#a7b4c8"/><circle cx="40" cy="16" r="1.5" fill="#a7b4c8"/>'
      : '<polygon points="92,10 94.6,17 102,17.4 96.2,22 98.2,29.2 92,25 85.8,29.2 87.8,22 82,17.4 89.4,17" fill="#fbbf24"/>';
    art = star + layers;
  }
  return `<div class="empty" role="status">
    <svg width="120" height="80" viewBox="0 0 120 80" aria-hidden="true"><rect width="120" height="80" rx="10" fill="#0f172a"/>${art}</svg>
    ${pageTitle ? `<h1 tabindex="-1">${title}</h1>` : `<h2>${title}</h2>`}<p>${text}</p>${action}</div>`;
}
const errorHtml = () => emptyHtml('error', t('error.title'), t('error.text'), `<button type="button" class="btn" data-retry>${t('error.retry')}</button>`, true);

const skCards = n => `<ol class="grid" aria-hidden="true">${Array.from({ length: n }, () => `<li><div class="card sk-card">
  <span class="sk w30"></span><span class="sk h24 w70"></span><span class="sk h28 w50"></span><span class="sk w90"></span><span class="sk w70"></span></div></li>`).join('')}</ol>`;
function skeletonHtml(route) {
  if (route.name === 'reports' || route.name === 'report') return headHtml({ title: t('reports.title') }) + `<div class="table-wrap" aria-hidden="true" style="padding:18px;display:grid;gap:18px">${'<span class="sk w90"></span>'.repeat(6)}</div>`;
  if (route.name === 'repo') return `<div aria-hidden="true" style="margin-top:56px"><div class="d-card" style="padding:20px 24px"><span class="sk h28 w50"></span><div style="height:14px"></div><span class="sk w70"></span></div>
    <div class="tiles">${'<div class="kpi"><span class="sk w50"></span><span class="sk h28 w70"></span></div>'.repeat(4)}</div>
    <div class="block" style="padding:20px"><span class="sk h200"></span></div></div>`;
  if (route.name === 'alerts' || route.name === 'streaks') return headHtml({ title: route.name === 'alerts' ? t('alerts.title') : t('streaks.title') }) + `<div class="table-wrap" aria-hidden="true" style="padding:18px;display:grid;gap:18px">${'<span class="sk w90"></span>'.repeat(4)}</div>`;
  const kpi = route.name === 'trending' ? kpisHtml(META || undefined) : '';
  return kpi + headHtml({ title: route.name === 'trending' ? t('route.trending') : t(route.name + '.title') }) + skCards(8);
}

// topics 是 meta.topics（config 的 topics.featured）；空陣列時不顯示
function topicChipsHtml(route, topics) {
  if (!topics.length) return '';
  return `<div class="chips" role="group" aria-label="${t('filter.topic')}">${['all', ...topics].map(x =>
    `<button type="button" class="chip" data-topic="${esc(x)}" aria-pressed="${route.topic === x}">${x === 'all' ? t('topic.all') : '#' + esc(x)}</button>`).join('')}</div>`;
}
function checkTopic(route, meta) {
  if (route.topic !== 'all' && !(meta.topics || []).includes(route.topic)) route.topic = 'all';
}
const hasTopic = (route, it) => route.topic === 'all' || (it.topics || []).includes(route.topic);
const topicEmptyHtml = route => emptyHtml('filter', esc(t('empty.topic', { topic: '#' + route.topic })), esc(t('empty.topicText')),
  `<button type="button" class="btn" data-topic="all">${t('empty.showAllTopics')}</button>`);

function countWithSeen(text, items) {
  const hasUnseen = items.some(it => isUnseen(it.full_name));
  return `<span>${esc(text)}</span>` + (hasUnseen ? `<span class="seen-legend"><span class="seen-dot" aria-hidden="true"></span>${esc(t('card.seen'))}</span>` : '');
}

// 篩選列與筆數在獨立的 #filters 區塊，和上方畫成同一張卡；
// 桌面寬度時這一塊吸頂，所以不能包在標題的容器裡。
function headHtml({ title, desc = '', rule = '', filters = '', count = '', srTitle = false }) {
  const foot = filters || count;
  return `<div class="head${foot ? ' has-foot' : ''}">
      <h1${srTitle ? ' class="sr"' : ''} tabindex="-1">${title}</h1>${desc ? `<p class="head-desc">${desc}</p>` : ''}
      ${rule ? `<div class="inset rule"><b>${t('alerts.ruleLabel')}</b><span>${rule}</span></div>` : ''}
    </div>${foot ? `<div class="head-foot${filters ? ' filters' : ''}"${filters ? ' id="filters"' : ''}>${filters}${count ? `<p class="head-count">${count}</p>` : ''}</div>` : ''}`;
}

let filtersOpen = false;
// langs、periods、sorts 為 null 時不顯示該組
function filtersHtml(route, langs, periods, sorts, topics) {
  const chips = langs?.length ? `<div class="chips" role="group" aria-label="${t('filter.lang')}">${langs.map(l =>
    `<button type="button" class="chip" data-lang="${esc(l)}" aria-pressed="${route.lang === l}">${l !== 'all' ? `<i class="dot" style="--c:${UI.langColor(langName(l))}"></i>` : ''}${esc(langName(l))}</button>`).join('')}</div>` : '';
  const per = periods ? `<div class="seg f-period" role="group" aria-label="${t('filter.period')}">${periods.map(k => `<button type="button" data-period="${k}" aria-pressed="${route.period === k}">${t('period.' + k)}</button>`).join('')}</div>` : '';
  const sort = sorts ? `<div class="seg f-sort" role="group" aria-label="${t('filter.sort')}">${sorts.map(k => `<button type="button" data-sort="${k}" aria-pressed="${route.sort === k}">${t('sort.' + k)}</button>`).join('')}</div>` : '';
  const hasActive = route.lang !== 'all' || route.topic !== 'all';
  const clear = hasActive ? `<button type="button" class="btn btn-sm f-clear" data-clear-filters>${esc(t('filter.clear'))}</button>` : '';
  const right = per || sort || clear ? `<div class="f-right f-group">${per}${sort}${clear}</div>` : '';
  const active = [route.lang !== 'all', route.topic !== 'all', sorts && route.sort !== sorts[0]].filter(Boolean).length;
  const toggle = `<button type="button" class="btn f-toggle" data-filters-toggle aria-expanded="${filtersOpen}" aria-controls="filters">${t('filter.toggle')}${active ? `<span class="badge">${active}<span class="sr">${t('filter.active')}</span></span>` : ''}${CARET}</button>`;
  return `<div class="f-row${filtersOpen ? ' open' : ''}">${toggle}
      <div class="f-left">${chips}${topicChipsHtml(route, topics)}</div>
      ${right}
    </div>`;
}

function listLangsFromTrending(trending) {
  return ['all', ...Object.keys(trending[PERIOD_ORDER.find(p => trending[p])] || {}).filter(k => k !== 'all')];
}

async function viewTrending(route, meta) {
  const data = await getData('trending');
  const periods = PERIOD_ORDER.filter(p => data[p]);
  if (!periods.includes(route.period)) route.period = periods[0] || 'daily';
  const langs = ['all', ...Object.keys(data[route.period] || {}).filter(k => k !== 'all')];
  if (!langs.includes(route.lang)) route.lang = 'all';
  checkTopic(route, meta);
  if (trendingHash(route) !== location.hash && location.hash.startsWith('#/trending')) history.replaceState(history.state, '', trendingHash(route));
  const board = data[route.period]?.[route.lang] || [];
  let list = board.filter(it => hasTopic(route, it));
  if (route.sort === 'stars') list = [...list].sort((a, b) => (b.period_stars ?? -1) - (a.period_stars ?? -1) || a.rank - b.rank);
  recordSeenLater(route, list, meta);
  const lname = route.lang === 'all' ? t('summary.allLangs') : langName(route.lang);
  const body = list.length
    ? `<ol class="grid" aria-label="${t('list.trending')}">${list.map(it => cardHtml(it, { unit: t('unit.' + route.period), showChange: route.sort === 'rank', markSeen: true })).join('')}</ol>`
    : board.length ? topicEmptyHtml(route)
    : isMissing(meta, route.period, route.lang)
    ? emptyHtml('error', esc(t('empty.missing', { board: boardName({ period: route.period, language: route.lang === 'all' ? null : route.lang }) })), esc(t('empty.missingText', { date: meta.data_date })),
        route.lang === 'all' ? '' : `<button type="button" class="btn" data-lang="all">${t('empty.showAll')}</button>`)
    : emptyHtml('filter', esc(t('empty.filter', { lang: lname })), esc(t('empty.filterText', { period: t('period.' + route.period), lang: lname })),
        `<button type="button" class="btn" data-lang="all">${t('empty.showAll')}</button>`);
  return kpisHtml(meta) + headHtml({
    title: t('route.trending'), desc: t('trending.desc'),
    filters: filtersHtml(route, langs, periods, ['rank', 'stars'], meta.topics || []),
    count: countWithSeen(t(list.length === 1 ? 'summary.countOne' : 'summary.count', { n: fmt(list.length) }) + t(route.sort === 'stars' ? 'summary.byStars' : 'summary.byRank'), list)
  }) + body;
}

// 清單資料放在 route.more，render 完成後由 watchMore 接上後續批次
function moreListHtml(route, meta, items, key, card, label) {
  const shown = items.slice(0, entry()[key] || PAGE_SIZE);
  recordSeenLater(route, shown, meta);
  route.more = { items, key, card, date: meta.data_date || '' };
  return `<ol class="grid" aria-label="${label}">${shown.map(card).join('')}</ol>
    <div class="list-more" id="listMore">${listMoreHtml(shown.length, items.length)}</div>`;
}
const listMoreHtml = (shown, total) => shown < total
  ? `<p class="list-status">${esc(t('list.progress', { shown: fmt(shown), n: fmt(total) }))}</p><button type="button" class="btn" id="moreBtn">${esc(t('list.more', { n: fmt(total - shown) }))}</button>`
  : `<p class="list-status">${esc(t('list.allShown', { n: fmt(total) }))}</p>`;

// 新的卡片接在清單後面，不重繪已顯示的卡片，鍵盤焦點與捲動位置不受影響。
// 按鈕給螢幕閱讀器與鍵盤使用：瀏覽模式移動閱讀位置時不一定捲動頁面，自動載入不一定會觸發。
let moreIO = null;
let loadMore = null;
function watchMore(more) {
  const list = $('#view ol.grid'), box = $('#listMore');
  if (!list || !box) return;
  loadMore = () => {
    const from = list.children.length;
    if (from >= more.items.length) return false;
    const batch = more.items.slice(from, from + PAGE_SIZE);
    list.insertAdjacentHTML('beforeend', batch.map(more.card).join(''));
    const shown = from + batch.length;
    entry()[more.key] = shown;
    recordSeen(batch.map(i => i.full_name), more.date);
    box.innerHTML = listMoreHtml(shown, more.items.length);
    $('#live').textContent = box.querySelector('.list-status').textContent;
    return true;
  };
  if (!('IntersectionObserver' in window)) return;
  const io = new IntersectionObserver(records => {
    // 焦點在按鈕上時不自動載入：載完最後一批會移除按鈕，焦點會掉回 body
    if (!records.some(r => r.isIntersecting) || document.activeElement?.id === 'moreBtn') return;
    if (list.children.length >= AUTO_LOAD_MAX || !loadMore()) { io.disconnect(); return; }
    // 接上後清單下方的區塊仍在範圍內時不會再觸發，重新觀察以取得新的初始判定
    io.unobserve(box);
    io.observe(box);
  }, { rootMargin: '0px 0px 400px 0px' });
  moreIO = io;
  io.observe(box);
}

async function viewNew(route, meta) {
  const bare = headHtml({ title: t('new.title'), desc: t('new.desc') });
  if (meta.is_first_day) return bare + emptyHtml('day1', t('empty.day1'), t('new.day1'));
  const [all, trending] = await Promise.all([getData('new').then(d => d.items), getData('trending')]);
  if (!all.length) return bare + emptyHtml('quiet', t('new.none'), t('new.noneText'), `<a class="btn" href="#/trending">${t('empty.viewTrending')}</a>`);
  const langs = listLangsFromTrending(trending);
  if (!langs.includes(route.lang)) route.lang = 'all';
  checkTopic(route, meta);
  if (location.hash === route.hash && newHash(route) !== route.hash) history.replaceState(history.state, '', newHash(route));
  const want = route.lang === 'all' ? null : langSlug(langName(route.lang));
  const byLang = all.filter(it => !want || langSlug(it.language || '') === want);
  const list = byLang.filter(it => hasTopic(route, it)).map((it, i) => ({ ...it, rank: i + 1 }));
  const head = headHtml({
    title: t('new.title'), desc: t('new.desc'),
    filters: filtersHtml(route, langs, null, null, meta.topics || []),
    count: countWithSeen(t(list.length === 1 ? 'summary.countOne' : 'summary.count', { n: fmt(list.length) }), list)
  });
  if (!list.length && byLang.length) return head + topicEmptyHtml(route);
  if (!list.length) {
    const lname = langName(route.lang);
    return head + emptyHtml('filter', esc(t('new.filterNone', { lang: lname })), esc(t('new.filterNoneText')), `<button type="button" class="btn" data-lang="all">${t('empty.showAll')}</button>`);
  }
  const card = it => cardHtml(it, { unit: t('unit.daily'), created: true, showNew: false, markSeen: true, nullLabel: it.from_search ? t('card.fromSearch') : '' });
  return head + moreListHtml(route, meta, list, 'newShown', card, t('new.list'));
}

const TRACKED_ORDER = {
  gain: (a, b) => (b.period_stars ?? -Infinity) - (a.period_stars ?? -Infinity),
  total: (a, b) => (b.stargazers ?? -1) - (a.stargazers ?? -1),
  recent: (a, b) => b.first_seen.localeCompare(a.first_seen)
};
async function viewTracked(route, meta) {
  const [all, trending] = await Promise.all([getData('tracked').then(d => d.items), getData('trending')]);
  const langs = listLangsFromTrending(trending);
  if (!langs.includes(route.lang)) route.lang = 'all';
  checkTopic(route, meta);
  // 載入期間已換到別的網址時不改寫，否則會蓋掉新的網址；新上榜與日增排行同理
  if (location.hash === route.hash && trackedHash(route) !== route.hash) history.replaceState(history.state, '', trackedHash(route));
  const want = route.lang === 'all' ? null : langSlug(langName(route.lang));
  const byLang = all.filter(it => !want || langSlug(it.language || '') === want);
  const list = byLang.filter(it => hasTopic(route, it))
    .sort((a, b) => TRACKED_ORDER[route.sort](a, b) || (b.stargazers ?? -1) - (a.stargazers ?? -1) || a.full_name.localeCompare(b.full_name))
    .map((it, i) => ({ ...it, rank: i + 1 }));
  const lname = route.lang === 'all' ? t('summary.allLangs') : langName(route.lang);
  const head = headHtml({
    title: t('tracked.title'), desc: t('tracked.desc'),
    filters: filtersHtml(route, langs, null, TRACKED_SORTS, meta.topics || []),
    count: countWithSeen(t(list.length === 1 ? 'tracked.summaryOne' : 'tracked.summary', { n: fmt(list.length) }) + t('tracked.by.' + route.sort), list)
  });
  if (!list.length && byLang.length) return head + topicEmptyHtml(route);
  if (!list.length) return head + emptyHtml('filter', esc(t('tracked.none', { lang: lname })), esc(t('tracked.noneText')), route.lang === 'all' ? '' : `<button type="button" class="btn" data-lang="all">${t('empty.showAll')}</button>`);
  const card = it => cardHtml(it, { unit: t('unit.daily'), firstSeen: route.sort === 'recent', markSeen: true });
  return head + moreListHtml(route, meta, list, 'trackedShown', card, t('tracked.list'));
}

async function viewDaily(route, meta) {
  const bare = headHtml({ title: t('daily.title'), desc: t('daily.desc') });
  if (meta.is_first_day) return bare + emptyHtml('day1', t('empty.day1'), t('daily.day1'));
  const [all, trending] = await Promise.all([getData('daily').then(d => d.items.slice(0, 50)), getData('trending')]);
  if (!all.length) return bare + emptyHtml('quiet', t('daily.none'), t('daily.noneText'));
  const langs = listLangsFromTrending(trending);
  if (!langs.includes(route.lang)) route.lang = 'all';
  checkTopic(route, meta);
  if (location.hash === route.hash && dailyHash(route) !== route.hash) history.replaceState(history.state, '', dailyHash(route));
  const want = route.lang === 'all' ? null : langSlug(langName(route.lang));
  const byLang = all.filter(it => !want || langSlug(it.language || '') === want);
  const list = byLang.filter(it => hasTopic(route, it)).map((it, i) => ({ ...it, rank: i + 1 }));
  const head = headHtml({
    title: t('daily.title'), desc: t('daily.desc'),
    filters: filtersHtml(route, langs, null, null, meta.topics || []),
    count: countWithSeen(t(list.length === 1 ? 'summary.countOne' : 'summary.count', { n: fmt(list.length) }), list)
  });
  if (!list.length && byLang.length) return head + topicEmptyHtml(route);
  if (!list.length) {
    const lname = langName(route.lang);
    return head + emptyHtml('filter', esc(t('daily.filterNone', { lang: lname })), esc(t('daily.filterNoneText')), `<button type="button" class="btn" data-lang="all">${t('empty.showAll')}</button>`);
  }
  recordSeenLater(route, list, meta);
  return head + `<ol class="grid" aria-label="${t('daily.list')}">${list.map(it => cardHtml(it, { unit: t('unit.gain'), markSeen: true })).join('')}</ol>`;
}

// 倍數長條用對數刻度：×3 與 ×114 都看得出長度差，又不會讓小倍數縮成一個點
const multBar = (x, maxX) => (maxX <= 1 ? 4 : Math.max(4, Math.round(Math.log(Math.max(x, 1)) / Math.log(maxX) * 120)));

async function viewStreaks(route, meta) {
  const headArgs = { title: t('streaks.title'), desc: esc(t('streaks.desc', { n: meta.streak_min_days })) };
  const items = (await getData('streaks')).items; // 後端排好，新的在前
  if (!items.length) return headHtml(headArgs) + emptyHtml('quiet', t('streaks.none'), esc(t('streaks.noneText', { n: meta.streak_min_days })), `<a class="btn" href="#/trending">${t('streaks.viewTrending')}</a>`);
  return headHtml({ ...headArgs, count: esc(t(items.length === 1 ? 'streaks.countOne' : 'streaks.count', { n: fmt(items.length) })) }) + `<div class="table-wrap"><table class="data">
    <caption class="sr">${t('streaks.title')}</caption>
    <thead><tr><th scope="col">${t('streaks.period')}</th><th scope="col">${t('streaks.repo')}</th><th scope="col" class="num">${t('streaks.days')}</th><th scope="col" class="num">${t('streaks.peak')}</th></tr></thead>
    <tbody>${items.map(s => `<tr>
        <td data-label="${t('streaks.period')}" class="mono date">${esc(s.start)} – ${esc(s.end)}${s.ongoing ? ` <span class="flag hot">${t('streaks.ongoing')}</span>` : ''}</td>
        <td class="repo"><a href="${repoHref(s.full_name)}">${nameHtml(s.full_name)}</a></td>
        <td data-label="${t('streaks.days')}" class="num">${fmt(s.days)}</td>
        <td data-label="${t('streaks.peak')}" class="num added">${s.peak == null ? '—' : `+${fmt(s.peak)}`}</td>
      </tr>`).join('')}</tbody></table></div>`;
}

async function viewAlerts(route, meta) {
  const rule = meta.alert_rule;
  const d = rule.baseline_days;
  const ruleText = t(d === 1 ? 'alerts.ruleOne' : 'alerts.rule', { d, m: rule.multiplier, min: fmt(rule.min_daily_stars), cool: rule.cooldown_days ? t(rule.cooldown_days === 1 ? 'alerts.coolOne' : 'alerts.cool', { c: rule.cooldown_days }) : '' });
  const headArgs = { title: t('alerts.title'), desc: t('alerts.desc'), rule: esc(ruleText) };
  const head = headHtml(headArgs);
  if (meta.is_first_day) return head + emptyHtml('day1', t('empty.day1'), esc(t('alerts.day1', { d })));
  const { items: list, other_rule: otherRule } = await getData('alerts');
  if (!list.length) return head + emptyHtml('quiet', t('alerts.none'), t('alerts.noneText'), `<a class="btn" href="#/daily">${t('empty.viewDaily')}</a>`);
  const rows = [...list].sort((a, b) => b.date.localeCompare(a.date) || (alertRatio(b) ?? -1) - (alertRatio(a) ?? -1) || b.added - a.added);
  const maxX = Math.max(1, ...rows.map(a => alertRatio(a) ?? 0));
  const base = esc(t('alerts.base', { d }));
  const rules = [ruleText, ...(otherRule ? [t('alerts.otherRule')] : [])].join(t('alerts.ruleJoin'));
  return headHtml({ ...headArgs, rule: esc(rules), count: esc(t(rows.length === 1 ? 'alerts.countOne' : 'alerts.count', { n: fmt(rows.length) })) }) + `<div class="table-wrap"><table class="data">
    <caption class="sr">${t('alerts.caption')}</caption>
    <thead><tr><th scope="col">${t('alerts.date')}</th><th scope="col">${t('alerts.repo')}</th><th scope="col" class="num">${t('alerts.added')}</th><th scope="col" class="num">${base}</th><th scope="col">${t('alerts.mult')}</th></tr></thead>
    <tbody>${rows.map((a, i) => {
      const x = alertRatio(a);
      // 同一天只在第一列寫日期；螢幕閱讀器仍念出每一列的日期
      const cont = i > 0 && rows[i - 1].date === a.date;
      const today = a.date === meta.data_date ? ` <span class="flag hot">${t('alerts.today')}</span>` : '';
      return `<tr${cont ? ' class="cont"' : ''}>
        <td data-label="${t('alerts.date')}" class="mono date">${cont ? `<span class="sr">${esc(a.date)}</span>` : esc(a.date) + today}</td>
        <td class="repo"><a href="${repoHref(a.full_name)}">${nameHtml(a.full_name)}</a></td>
        <td data-label="${t('alerts.addedShort')}" class="num added">+${fmt(a.added)}</td>
        <td data-label="${base}" class="num">${a.baseline == null ? t('alerts.noBase') : a.baseline.toLocaleString('en-US', { maximumFractionDigits: 1 })}</td>
        <td data-label="${t('alerts.mult')}">${x == null ? '—' : `<span class="mult-bar" style="width:${multBar(x, maxX)}px" aria-hidden="true"></span><span class="mult">×${x.toFixed(1)}</span>`}</td>
      </tr>`;
    }).join('')}</tbody></table></div>`;
}

// 期間結束日距最新資料日期 REPORT_NEW_DAYS 天內的報告標為新報告，與 meta.reports_new 一致
const REPORT_NEW_DAYS = 7;
const isNewReport = (r, meta) => !!meta.data_date && toMs(meta.data_date) - toMs(r.end) <= REPORT_NEW_DAYS * DAY;
const reportHref = r => `#/reports/${r.kind}/${encodeURIComponent(r.period)}`;
const shortRange = r => `${r.start.slice(5)} – ${r.end.slice(5)}`;

async function viewReports(route, meta) {
  const kinds = ['all', ...REPORT_KINDS];
  const seg = kinds.map(k => `<button type="button" data-rkind="${k}" aria-pressed="${route.kind === k}">${t('reports.kind.' + k)}</button>`).join('');
  const all = (await getData('reports/index')).items;
  const list = all.filter(r => route.kind === 'all' || r.kind === route.kind);
  const head = headHtml({ title: t('reports.title'), desc: t('reports.desc'),
    filters: `<div class="f-row"><div class="seg" role="group" aria-label="${t('reports.kindLabel')}">${seg}</div></div>`,
    count: esc(t(list.length === 1 ? 'reports.countOne' : 'reports.count', { n: fmt(list.length) })) });
  if (!list.length) return head + emptyHtml('quiet', t('reports.none'), t('reports.noneText'));
  const groups = new Map();
  for (const r of list) { const y = r.end.slice(0, 4); if (!groups.has(y)) groups.set(y, []); groups.get(y).push(r); }
  return head + [...groups].map(([y, rs]) => `<section class="block clip rp-year" aria-labelledby="rpy${esc(y)}"><div class="block-head"><h2 id="rpy${esc(y)}">${esc(y)}</h2></div>
    <ol class="rp-list">${rs.map(r => {
      const fresh = isNewReport(r, meta);
      return `<li><article class="rp-item">
        <div class="rp-top"><span class="rp-kind ${esc(r.kind)}">${t('reports.kind.' + r.kind)}</span><span class="mono">${esc(r.period)}</span><span class="rp-range">${esc(shortRange(r))}</span>${fresh ? `<span class="flag new">${t('reports.newBadge')}</span>` : ''}</div>
        <h3 class="name"><a href="${reportHref(r)}">${esc(t('reports.title.' + r.kind, { period: r.period }))}</a></h3>
        ${r.top?.length ? `<p class="rp-tops"><span class="sr">${t('reports.top')}</span>${r.top.map(n => `<span>${nameHtml(n)}</span>`).join('')}</p>` : ''}
      </article></li>`;
    }).join('')}</ol></section>`).join('');
}

// 項目取自報告內文，標上內文的語言。html 已由 report_html 跳脫。
// 回傳的 nav 是寬螢幕的側欄目錄（含重點專案）；mobile 是標題卡裡只列段落的收合目錄
function tocHtml(html, lang) {
  const tpl = document.createElement('template');
  tpl.innerHTML = html;
  const sections = [];
  for (const el of tpl.content.querySelectorAll('.rp-sec[id], .rp-pick[id]')) {
    if (el.matches('.rp-sec')) sections.push({ id: el.id, text: el.querySelector('h2')?.textContent || '', picks: [] });
    else if (sections.length) {
      const h3 = el.querySelector('h3');
      h3?.querySelector('.rp-gain')?.remove();
      const full = h3?.textContent || '';
      // 目錄寬度有限，只列 repo 名稱，完整名稱放在 title
      h3?.querySelector('.own')?.remove();
      sections.at(-1).picks.push({ id: el.id, text: h3?.textContent || '', full });
    }
  }
  if (sections.length < 2) return { nav: '', mobile: '' };
  const item = it => `<button type="button" data-toc="${esc(it.id)}" title="${esc(it.full || it.text)}">${esc(it.text)}</button>`;
  const ol = picks => `<ol${lang ? ` lang="${esc(lang)}"` : ''}>${sections.map(sec => `<li>${item(sec)}${
    picks && sec.picks.length ? `<ol>${sec.picks.map(p => `<li>${item(p)}</li>`).join('')}</ol>` : ''}</li>`).join('')}</ol>`;
  return {
    nav: `<nav class="rp-toc" aria-labelledby="tocT"><p class="rp-toc-t" id="tocT">${t('reports.toc')}</p>${ol(true)}</nav>`,
    mobile: `<details class="rp-toc-m"><summary>${t('reports.toc')}</summary>${ol(false)}</details>`
  };
}

async function viewReport(route) {
  const key = `reports/${route.kind}/${route.period}`;
  let rp;
  try { rp = await getData(key); }
  catch (e) {
    if (e instanceof NotFound) return backHtml('#/reports', t('reports.toList')) + emptyHtml('quiet', t('reports.notFound'), esc(t('reports.notFoundText', { period: route.period })), `<a class="btn" href="#/reports">${t('reports.toList')}</a>`, true);
    throw e;
  }
  const idx = (await getData('reports/index')).items.filter(r => r.kind === rp.kind);
  const i = idx.findIndex(r => r.period === rp.period);
  const newer = i > 0 ? idx[i - 1] : null, older = i >= 0 && i < idx.length - 1 ? idx[i + 1] : null;
  const nav = (newer || older) ? `<nav class="rp-nav" aria-label="${t('reports.navLabel')}">
      ${older ? `<a class="btn" href="${reportHref(older)}">${ICON.back}${esc(t('reports.older', { period: older.period }))}</a>` : '<span></span>'}
      ${newer ? `<a class="btn" href="${reportHref(newer)}">${esc(t('reports.newer', { period: newer.period }))}<span class="rot">${ICON.back}</span></a>` : ''}
    </nav>` : '';
  const toc = tocHtml(rp.html, rp.lang);
  const end = rp.end.slice(0, 4) === rp.start.slice(0, 4) ? rp.end.slice(5) : rp.end;
  const note = rp.kind === 'weekly' ? t('reports.periodNote.weekly') : t('reports.periodNote.monthly');
  const titleText = t('reports.title.' + rp.kind, { period: rp.period });
  return `${backHtml('#/reports', t('reports.toList'))}
    <div class="d-mini" hidden><div class="d-mini-in">${backHtml('#/reports', t('reports.toList'), 'd-mini-back')}<span class="d-mini-title">${esc(titleText)}</span></div></div>
    <div class="rp-layout">${toc.nav}<div class="rp-page">
    <section class="rp-titlecard"><div class="rp-head">
      <div><h1 tabindex="-1">${esc(titleText)}</h1>
      <p class="rp-meta"><span class="mono">${esc(rp.start)} – ${esc(end)}</span> · ${esc(note)}</p></div>
      ${rp.url ? `<a class="btn rp-src" href="${esc(rp.url)}" target="_blank" rel="noopener noreferrer">${t('reports.source')}${ICON.external}<span class="sr">${t('newTab')}</span></a>` : ''}
    </div>${toc.mobile}</section>
    <div class="report"${rp.lang ? ` lang="${esc(rp.lang)}"` : ''}>${rp.html}</div>
    ${nav}</div></div>`;
}

const RANGES = { '30': 30, '90': 90, '365': 365, all: Infinity };
const HIST_SHOWN = 10;         // Trending 上榜紀錄一開始顯示的列數，其餘按「顯示全部」才展開
// 每日序列的來源標記：b 回補、s 每日實測、i 快照缺日的線性補齊（calc.js）
const SRC_LABEL = { b: 'chart.backfill', s: 'chart.measured', i: 'chart.estimated' };
let detailSeries = null;

// cls：頁面上的返回按鈕用 back；精簡列裡的那一份用 d-mini-back，兩者行為相同
function backHtml(fallbackHref = '#/trending', fallbackLabel = t('repo.toTrending'), cls = 'back') {
  const from = history.state?.from;
  if (from) {
    const label = from.label;
    const sep = LOCALE === 'en' || /^[A-Za-z0-9]/.test(label) ? ' ' : '';
    return `<button type="button" class="btn ${cls}" data-back>${ICON.back}<span>${esc(t('repo.back', { sep, label }))}</span></button>`;
  }
  return `<a class="btn ${cls}" href="${fallbackHref}">${ICON.back}<span>${fallbackLabel}</span></a>`;
}

async function viewRepo(route) {
  const notFound = () => backHtml() + emptyHtml('quiet', t('repo.notFound'), t('repo.notFoundText', { name: `<b>${esc(route.full)}</b>` }), `<a class="btn" href="#/trending">${t('empty.viewTrending')}</a>`, true);
  // 合法的 repo 路徑沒有空段、. 或 ..；瀏覽器會解析請求網址的 . 與 ..，讀到 repos/ 以外的檔案
  if (route.full.split('/').some(s => s === '' || s === '.' || s === '..')) return notFound();
  let det;
  try { det = await getData('repos/' + route.full); }
  catch (e) {
    if (e instanceof NotFound) return notFound();
    throw e;
  }
  const full = det.full_name;
  const series = buildSeries(det);
  const total = det.stargazers ?? (series ? series[series.length - 1].c : null);
  // 近 N 日以最新資料日期為準；序列較早結束的 repo（例如 gone）沒有這段期間的資料
  const end = META?.data_date ? toMs(META.data_date) : (series ? series[series.length - 1].t : 0);
  const tileNote = n => ['b', 'i'].filter(k => lastDays(series, n, end).some(p => p.n !== null && p.gainSource === k)).map(k => t(k === 'b' ? 'tile.backfill' : 'tile.estimated')).join(LOCALE === 'en' ? ', ' : '、');
  const none = `<dd class="none">${t('tile.none')}</dd>`;
  const statTile = (label, n) => {
    const v = series ? sumLast(series, n, end) : null;
    return `<div class="kpi"><dt>${t(label)}</dt>${v === null ? none : `<dd class="${v < 0 ? 'neg' : 'acc'}">${signed(v)}${tileNote(n) ? `<small class="note">${tileNote(n)}</small>` : ''}</dd>`}</div>`;
  };
  const days = new Set((det.trending || []).map(r => r[0])).size;
  const ghUrl = 'https://github.com/' + full.split('/').map(encodeURIComponent).join('/');
  const text = descText(det);
  const translated = isTranslated(det);
  const range = entry().range || 'all';

  const note = det.note ? `<section class="note-box" aria-labelledby="noteT"><h2 id="noteT">${ICON.note}${t('note.title')}</h2><p>${esc(det.note.text)}</p>
      <div class="note-foot">${det.note.updated ? `<span>${esc(t('note.updated', { date: det.note.updated }))}</span>` : ''}${det.note.article_url ? `<a href="${esc(det.note.article_url)}" target="_blank" rel="noopener noreferrer">${t('note.read')} ↗<span class="sr">${t('newTab')}</span></a>` : ''}</div></section>` : '';

  const core = det.starcore ? `<section class="core-box" aria-labelledby="coreT"><h2 id="coreT"><span class="core-ic" aria-hidden="true"></span>${t('core.title')}</h2>
      <p>${esc(t('core.rating', { rating: det.starcore.rating }))}<a href="${esc(det.starcore.url)}" target="_blank" rel="noopener noreferrer">${t('core.read')} ↗<span class="sr">${t('newTab')}</span></a></p></section>` : '';

  const tiles = `<dl class="tiles" aria-label="${t('tiles.label')}">
    <div class="kpi"><dt>${t('tile.total')}</dt>${total !== null ? `<dd>${fmt(total)}</dd>` : none}</div>
    ${statTile('tile.d7', 7)}${statTile('tile.d30', 30)}
    <div class="kpi"><dt>${t('tile.days')}</dt><dd>${fmt(days)}<small>${t(days === 1 ? 'tile.dayUnitOne' : 'tile.dayUnit')}</small></dd></div>
  </dl>`;

  const hasI = !!series?.some(p => p.s === 'i');
  const rangeSeg = Object.keys(RANGES).map(k => `<button type="button" data-range="${k}" aria-pressed="${range === k}">${t('chart.r' + k)}</button>`).join('');
  const blockHead = (id, title, desc, extra = '') => `<div class="block-head"><div><h2 id="${id}">${title}</h2><p>${desc}</p></div>${extra}</div>`;
  const charts = series && series.length > 1 ? `
    <section class="block" aria-labelledby="chT">
      ${blockHead('chT', t('chart.history'), t('chart.desc'), `<div class="seg" role="group" aria-label="${t('chart.range')}">${rangeSeg}</div>`)}
      <div class="charts">
        <section class="panel" aria-labelledby="c1t">
          <div class="panel-head"><h3 id="c1t">${t('chart.cum')}</h3><span class="sub" id="c1sub"></span>
            <div class="legend"><span><i class="lg-line"></i>${t('chart.backfill')}</span><span><i class="lg-line s"></i>${t('chart.measured')}</span>${hasI ? `<span><i class="lg-line i"></i>${t('chart.estimated')}</span>` : ''}</div></div>
          <div class="chart" id="chartCum" tabindex="0" role="group" aria-roledescription="${t('chart.cumType')}" aria-label="${t('chart.cumAria')}"></div>
        </section>
        <section class="panel" aria-labelledby="c2t">
          <div class="panel-head"><h3 id="c2t">${t('chart.daily')}</h3><span class="sub" id="c2sub"></span>
            <div class="legend"><span><i class="lg-bar"></i>${t('chart.backfill')}</span><span><i class="lg-bar s"></i>${t('chart.measured')}</span>${hasI ? `<span><i class="lg-bar i"></i>${t('chart.estimated')}</span>` : ''}</div></div>
          <div class="chart" id="chartDaily" tabindex="0" role="group" aria-roledescription="${t('chart.barType')}" aria-label="${t('chart.dailyAria')}"></div>
        </section>
      </div>
    </section>`
    : `<section class="block" aria-labelledby="chT">${blockHead('chT', t('chart.history'), t('chart.desc'))}
        <div class="block-body"><div class="inset empty-inset"><b>${t('chart.collecting')}</b><span>${t('chart.collectingText')}</span></div></div></section>`;
  route.series = series && series.length > 1 ? series : null;

  const trRows = [...(det.trending || [])].sort((a, b) => b[0].localeCompare(a[0]) || a[3] - b[3]);
  const table = `<section class="block clip" aria-labelledby="hT">${blockHead('hT', t('hist.title'), t('hist.desc'))}` + (trRows.length
    ? `<table class="data"><caption class="sr">${t('hist.title')}</caption>
      <thead><tr><th scope="col">${t('hist.date')}</th><th scope="col">${t('hist.period')}</th><th scope="col">${t('hist.lang')}</th><th scope="col" class="num">${t('hist.rank')}</th></tr></thead>
      <tbody>${trRows.map(([dt, p, l, rk], i) => `<tr${i >= HIST_SHOWN ? ' hidden' : ''}><td data-label="${t('hist.date')}" class="mono date">${esc(dt)}</td><td data-label="${t('hist.period')}">${PERIOD_ORDER.includes(p) ? t('period.' + p) : esc(p)}</td><td data-label="${t('hist.lang')}">${l ? esc(langName(l)) : t('hist.allLangs')}</td><td data-label="${t('hist.rank')}" class="num"><b>#${rk}</b></td></tr>`).join('')}</tbody></table>
      ${trRows.length > HIST_SHOWN ? `<div class="block-foot"><button type="button" class="link-btn" data-hist-more>${esc(t('hist.more', { n: fmt(trRows.length) }))}</button></div>` : ''}</section>`
    : `<div class="block-body"><div class="inset empty-inset"><b>${t('hist.none')}</b><span>${t('hist.noneText')}</span></div></div></section>`);

  return `${backHtml()}
    <div class="d-mini" hidden><div class="d-mini-in">${backHtml(undefined, undefined, 'd-mini-back')}<span class="d-mini-title">${nameHtml(full)}</span></div></div>
    <section class="d-card"><div class="d-head">
      <h1 tabindex="-1">${nameHtml(full)}</h1>
      <div class="d-badges">
        <span class="state ${esc(det.state)}">${t('state.' + det.state) === 'state.' + det.state ? esc(det.state) : t('state.' + det.state)}</span>
        ${det.archived ? `<span class="state archived">${t('repo.archived')}</span>` : ''}
        <a class="btn" href="${ghUrl}" target="_blank" rel="noopener noreferrer">${ICON.github}${t('repo.openGitHub')}${ICON.external}<span class="sr">${t('newTab')}</span></a>
      </div>
      ${translated ? `<div class="d-desc">
        <p lang="${esc(trLang())}">${esc(text)}</p>
        <details class="inset d-orig"><summary title="${esc(t('card.aiTitle', { lang: trLangName() }))}">${t('repo.showOriginal')}</summary>${det.description ? `<p class="orig">${esc(det.description)}</p>` : `<p class="orig none">${t('card.noOriginal')}</p>`}</details>
      </div>` : `<div class="d-desc">${text ? `<p>${esc(text)}</p>` : `<p style="color:var(--muted)">${t('card.noDesc')}</p>`}</div>`}
      ${note}${core}
    </div>
    <div class="d-foot">
      <dl class="d-meta">
        <div><dt>${t('repo.lang')}</dt><dd>${langHtml(det.language)}</dd></div>
        <div><dt>${t('repo.created')}</dt><dd class="mono">${esc(det.created_at || '—')}</dd></div>
        <div><dt>${t('repo.firstSeen')}</dt><dd class="mono">${esc(det.first_seen || '—')}</dd></div>
      </dl>
      ${det.topics?.length ? `<ul class="topics" aria-label="${t('repo.topics')}">${det.topics.map(x => `<li>${(META?.topics || []).includes(x) ? `<a href="#/tracked?topic=${encodeURIComponent(x)}">${esc(x)}</a>` : esc(x)}</li>`).join('')}</ul>` : ''}
    </div></section>
    ${tiles}${charts}${table}`;
}

const SVGNS = 'http://www.w3.org/2000/svg';
function niceTicks(min, max, count = 4) {
  if (max === min) max = min + 1;
  const raw = (max - min) / count, mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw);
  const lo = Math.floor(min / step) * step, hi = Math.ceil(max / step) * step;
  const ticks = [];
  for (let v = lo; v <= hi + step / 2; v += step) ticks.push(Math.round(v));
  return { lo, hi, ticks, step };
}
// 刻度縮寫用 k / M；間距不夠大時寫完整數字，避免相鄰刻度看起來一樣
function shortNum(v, step) {
  if (v === 0) return '0';
  if (step >= 1e6) return (v / 1e6).toFixed(v % 1e6 ? 1 : 0) + 'M';
  if (step >= 1000) return (v / 1000).toFixed(v % 1000 ? 1 : 0) + 'k';
  return fmt(v);
}
const MOBILE_PLOT_W = 420;     // 圖表繪圖區窄於這個寬度時，x 軸只留頭、中、尾三個刻度
function xTicks(data, plotW) {
  const days = data.length, maxN = Math.max(2, Math.floor(plotW / 90));
  let cand;
  if (days > 730) {
    cand = data.map((p, i) => ({ p, i })).filter(({ p }) => p.date.endsWith('-01-01')).map(({ p, i }) => ({ i, label: p.date.slice(0, 4) }));
    if (!cand.length) cand = [{ i: 0, label: data[0].date.slice(0, 4) }];
  } else if (days > 100) {
    cand = data.map((p, i) => ({ p, i })).filter(({ p }) => p.date.endsWith('-01')).map(({ p, i }) => ({ i, label: p.date.slice(0, 7) }));
  } else {
    const every = days <= 14 ? 1 : 7;
    cand = data.map((p, i) => ({ p, i })).filter(({ i }) => (days - 1 - i) % every === 0).map(({ p, i }) => ({ i, label: p.date.slice(5) }));
  }
  if (plotW < MOBILE_PLOT_W && cand.length > 3) return [cand[0], cand[Math.floor((cand.length - 1) / 2)], cand[cand.length - 1]];
  const step = Math.ceil(cand.length / maxN);
  return cand.filter((_, k) => (cand.length - 1 - k) % step === 0);
}
function el(tag, attrs, parent) {
  const e = document.createElementNS(SVGNS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (parent) parent.appendChild(e);
  return e;
}

// kind：'cum'（累計折線）| 'bar'（每日新增長條）
function drawChart(box, full, kind, subEl, rangeKey) {
  const days = RANGES[rangeKey];
  const data = days === Infinity ? full : full.slice(-days);
  const W = box.clientWidth, H = box.clientHeight;
  if (!W || !H) return;
  const m = { l: 64, r: 12, t: 12, b: 28 };
  const pw = W - m.l - m.r, ph = H - m.t - m.b;
  box.innerHTML = '';
  const svg = el('svg', { viewBox: `0 0 ${W} ${H}`, 'aria-hidden': 'true' }, box);

  let items, binDays = 1;
  if (kind === 'bar') {
    // 點數太多時分組（7 日／30 日合計），從最新一天往回切；只在回補（b）與快照時期（s、i）的分界斷開。
    // 組內有任何一天是 i 就整組標為推算。
    if (data.length > pw / 3) binDays = data.length / 7 <= pw / 3 ? 7 : 30;
    const era = p => (p.s === 'b' ? 'b' : 'snap');
    items = [];
    for (let end = data.length; end > 0;) {
      let start = Math.max(0, end - binDays);
      for (let k = end - 2; k >= start; k--) if (era(data[k]) !== era(data[end - 1])) { start = k + 1; break; }
      const chunk = data.slice(start, end);
      end = start;
      const known = chunk.filter(p => p.n !== null);
      const iDays = chunk.filter(p => p.gainSource === 'i').length;
      items.unshift({ from: chunk[0].date, to: chunk[chunk.length - 1].date, days: chunk.length, iDays,
        v: known.length ? known.reduce((s, p) => s + p.n, 0) : null, s: iDays ? 'i' : chunk[0].s });
    }
    if (subEl) subEl.textContent = binDays === 1 ? t('chart.perDay') : t('chart.perN', { n: binDays });
  } else {
    items = data;
    if (subEl) subEl.textContent = `${data[0].date} – ${data[data.length - 1].date}`;
  }

  const vals = kind === 'bar' ? items.map(d => d.v ?? 0) : items.map(d => d.c);
  const y = kind === 'bar' ? niceTicks(Math.min(0, ...vals), Math.max(0, ...vals)) : niceTicks(Math.min(...vals), Math.max(...vals));
  const sy = v => m.t + ph - (v - y.lo) / (y.hi - y.lo) * ph;
  const n = items.length;
  const sx = kind === 'bar' ? i => m.l + (i + 0.5) * pw / n : i => m.l + (n === 1 ? pw / 2 : i / (n - 1) * pw);

  for (const v of y.ticks) {
    el('line', { x1: m.l, x2: W - m.r, y1: sy(v), y2: sy(v), class: 'grid-l' }, svg);
    el('text', { x: m.l - 8, y: sy(v) + 5, 'text-anchor': 'end' }, svg).textContent = shortNum(v, y.step);
  }
  el('line', { x1: m.l, x2: W - m.r, y1: m.t + ph, y2: m.t + ph, class: 'axis-l' }, svg);
  if (kind === 'bar' && y.lo < 0) el('line', { x1: m.l, x2: W - m.r, y1: sy(0), y2: sy(0), class: 'axis-l zero' }, svg);
  for (const tk of xTicks(data, pw)) {
    const xi = kind === 'bar' ? m.l + (tk.i + 0.5) * pw / data.length : m.l + (data.length === 1 ? pw / 2 : tk.i / (data.length - 1) * pw);
    el('line', { x1: xi, x2: xi, y1: m.t + ph, y2: m.t + ph + 4, class: 'axis-l' }, svg);
    el('text', { x: xi, y: H - 6, 'text-anchor': 'middle' }, svg).textContent = tk.label;
  }

  if (kind === 'cum') {
    const firstS = items.findIndex(p => p.s === 's');
    // 降採樣：每像素最多約 1.5 點，保留來源切換點與末點
    const stride = Math.max(1, Math.floor(n / (pw * 1.5)));
    const pick = (a, b) => { const out = []; for (let i = a; i <= b; i += stride) out.push(i); if (out[out.length - 1] !== b) out.push(b); return out; };
    const path = idx => idx.map((i, k) => `${k ? 'L' : 'M'}${sx(i).toFixed(1)},${sy(items[i].c).toFixed(1)}`).join('');
    const bEnd = firstS === -1 ? n - 1 : Math.max(0, firstS - 1);
    if (firstS !== 0) el('path', { d: path(pick(0, bEnd)), class: 'ln-b' }, svg);
    if (firstS !== -1) {
      // 第一筆快照之後：相鄰兩點都是實測畫實線，其中有推算點畫點線
      const seg = i => (items[i].s === 'i' || items[i + 1].s === 'i' ? 'i' : 's');
      for (let a = Math.max(0, firstS - 1); a < n - 1;) {
        let b = a + 1;
        while (b < n - 1 && seg(b) === seg(a)) b++;
        el('path', { d: path(pick(a, b)), class: 'ln-' + seg(a) }, svg);
        a = b;
      }
      const measuredCount = n - firstS;
      const dense = measuredCount > 1 && pw / measuredCount < 18;
      for (let i = firstS; i < n; i += stride) {
        if (items[i].s !== 's') continue;
        const isolated = (i === firstS || items[i - 1].s !== 's') && (i === n - 1 || items[i + 1].s !== 's');
        if (!dense || isolated || i === n - 1) el('circle', { cx: sx(i), cy: sy(items[i].c), r: 4, class: 'pt-s' }, svg);
      }
    }
  } else {
    const bw = Math.max(1, pw / n - (pw / n > 4 ? 2 : 0));
    items.forEach((d, i) => {
      if (d.v === null) return;
      const h = Math.max(d.v !== 0 ? 1 : 0, Math.abs(sy(d.v) - sy(0)));
      el('rect', { x: sx(i) - bw / 2, y: d.v < 0 ? sy(0) : sy(0) - h, width: bw, height: h, rx: bw > 6 ? 2 : 0, class: 'bar-' + d.s }, svg);
    });
  }

  const hover = el('g', { style: 'display:none' }, svg);
  const hl = kind === 'bar' ? el('rect', { class: 'bar-hl', y: m.t, height: ph }, hover) : null;
  const cross = el('line', { class: 'cross', y1: m.t, y2: m.t + ph }, hover);
  const dot = kind === 'cum' ? el('circle', { r: 5, class: 'hover-pt' }, hover) : null;
  const tip = document.createElement('div');
  tip.className = 'tip'; tip.hidden = true;
  box.appendChild(tip);

  let cur = -1;
  const show = i => {
    cur = Math.max(0, Math.min(n - 1, i));
    const d = items[cur], x = sx(cur);
    hover.style.display = '';
    cross.setAttribute('x1', x); cross.setAttribute('x2', x);
    if (dot) { dot.setAttribute('cx', x); dot.setAttribute('cy', sy(d.c)); }
    if (hl) { const w = pw / n; hl.setAttribute('x', x - w / 2); hl.setAttribute('width', w); }
    const src = t(SRC_LABEL[d.s] || 'chart.backfill') + (d.days > 1 && d.iDays ? t('chart.estDays', { n: d.iDays, total: d.days }) : '');
    const dateLabel = kind === 'bar' && d.from !== d.to ? `${d.from} – ${d.to}` : (d.date || d.from);
    const valLabel = kind === 'cum' ? `${fmt(d.c)} ★` : (d.v === null ? t('chart.noData') : signed(d.v));
    tip.innerHTML = `<div class="t-date">${dateLabel}</div><div class="t-val">${valLabel}</div><div class="t-src ${d.s === 'b' ? '' : esc(d.s)}"><i></i>${src}</div>`;
    tip.hidden = false;
    const tw = tip.offsetWidth;
    let left = x + 12;
    if (left + tw > W) left = x - tw - 12;
    tip.style.left = Math.max(0, left) + 'px';
    $('#live').textContent = t(kind === 'cum' ? 'chart.liveCum' : 'chart.liveBar', { date: dateLabel, v: valLabel, src });
  };
  const hide = () => { hover.style.display = 'none'; tip.hidden = true; cur = -1; };
  const idxAt = px => kind === 'bar' ? Math.floor((px - m.l) / pw * n) : Math.round((px - m.l) / pw * (n - 1));
  box.onpointermove = e => { const r = box.getBoundingClientRect(); show(idxAt(e.clientX - r.left)); };
  box.onpointerdown = e => { const r = box.getBoundingClientRect(); show(idxAt(e.clientX - r.left)); };
  // 觸控點按後瀏覽器緊接著送出 pointerleave；觸控的提示留到圖表失去焦點才收起
  box.onpointerleave = e => { if (e.pointerType !== 'touch') hide(); };
  box.onblur = hide;
  box.onkeydown = e => {
    const step = e.shiftKey ? 10 : 1;
    if (e.key === 'ArrowRight') show(cur < 0 ? n - 1 : cur + step);
    else if (e.key === 'ArrowLeft') show(cur < 0 ? n - 1 : cur - step);
    else if (e.key === 'Home') show(0);
    else if (e.key === 'End') show(n - 1);
    else if (e.key === 'Escape') hide();
    else return;
    e.preventDefault();
  };
}
function drawCharts() {
  if (!detailSeries) return;
  const range = entry().range || 'all';
  const a = $('#chartCum'), b = $('#chartDaily');
  if (a) drawChart(a, detailSeries, 'cum', $('#c1sub'), range);
  if (b) drawChart(b, detailSeries, 'bar', $('#c2sub'), range);
}
const chartRO = new ResizeObserver(() => drawCharts());

// 頁面函式把要記錄的 repo 與圖表序列放在這次 render 的 route 上，
// render 確認自己仍是最新的一次後才使用，被取代的 render 不會影響目前的頁面。
let renderToken = 0;
function recordSeenLater(route, items, meta) { route.seen = { names: items.map(i => i.full_name), date: meta.data_date || '' }; }

// mode：'new' 新頁面（捲到頂、焦點移到標題）｜'restore' 返回（還原捲動與焦點）｜
//       'update' 同一頁更新（保留捲動）｜'init' 第一次載入
async function render(mode = 'update') {
  const token = ++renderToken, index = idx;
  const route = parseRoute();
  currentRoute = route;
  // repo 詳細頁與報告閱讀頁的分頁列跟著捲走，捲動後由精簡列貼齊視窗頂端
  $('#subnav').classList.toggle('scrolls', route.name === 'repo' || route.name === 'report');
  detailSeries = null;
  chartRO.disconnect();
  moreIO?.disconnect();
  moreIO = null;
  const view = $('#view');
  document.title = (route.name === 'repo' ? route.full : route.name === 'report' ? routeLabel(route) : t('route.' + route.name)) + t('title.suffix');
  renderTabs(route, META);

  let skeletonShown = false;
  const skTimer = setTimeout(() => {
    if (token !== renderToken) return;
    skeletonShown = true;
    view.innerHTML = skeletonHtml(route);
    view.setAttribute('aria-busy', 'true');
    $('#live').textContent = t('live.loading');
    afterPaint(mode, route, true);
  }, SKELETON_DELAY);

  try {
    const meta = await getData('meta');
    if (token !== renderToken) return;
    // 讀取期間索引已重設時，索引比這份 META 新。
    if (index === idx && META && (META.generated_at !== meta.generated_at || META.data_date !== meta.data_date)) refreshSearch();
    META = meta; // 卡片的名次變化等需要 meta，先存起來再組頁面
    const viewFn = { trending: viewTrending, tracked: viewTracked, new: viewNew, daily: viewDaily, alerts: viewAlerts, streaks: viewStreaks, reports: viewReports, report: viewReport, repo: viewRepo }[route.name];
    const html = await viewFn(route, meta);
    if (token !== renderToken) return;
    clearTimeout(skTimer);
    renderHeaderAndNotice(meta);
    renderTabs(route, meta);
    // 只捲動分頁列，不用 scrollIntoView，否則整頁也會捲動
    const cur = $('#tabs [aria-current="page"]'), tabs = $('#tabs');
    if (cur && (cur.offsetLeft + cur.offsetWidth > tabs.scrollLeft + tabs.clientWidth || cur.offsetLeft < tabs.scrollLeft)) tabs.scrollLeft = cur.offsetLeft - 16;
    view.innerHTML = html;
    if (route.name === 'report' && entry().expandedSections) {
      for (const b of view.querySelectorAll('[data-more-rows]')) {
        if (entry().expandedSections.includes(b.closest('.rp-sec').id)) expandReportRows(b);
      }
    }
    view.removeAttribute('aria-busy');
    if (skeletonShown) $('#live').textContent = t('live.loaded');
    if (route.seen) recordSeen(route.seen.names, route.seen.date);
    detailSeries = route.series || null;
  } catch (e) {
    if (token !== renderToken) return;
    clearTimeout(skTimer);
    console.error(e);
    view.innerHTML = (route.name === 'trending' ? kpisHtml(null) : '') + errorHtml();
    view.removeAttribute('aria-busy');
    $('#live').textContent = t('live.failed');
  }
  if (detailSeries) {
    drawCharts();
    chartRO.observe($('#chartCum'));
  }
  measureSticky();
  afterPaint(mode, route, false);
  if (route.more) watchMore(route.more);
}

// restore 模式在骨架階段不捲動、不移焦點，內容到了才還原捲動與焦點。
function afterPaint(mode, route, isSkeleton) {
  const view = $('#view');
  if (mode === 'restore' || mode === 'init') {
    if (isSkeleton) return;
    const st = entry();
    if (mode === 'init' && !st.scrollY && !st.focusHref) return;
    restoreScroll(st.scrollY || 0);
    const links = st.focusHref ? matchingLinks(st.focusHref) : [];
    const target = links[st.focusIndex] || links[0];
    // 按下連結後已捲到別處時不還原焦點，否則按 Tab 會突然跳回連結。
    const stayed = Math.abs((st.scrollY || 0) - st.focusY) <= 1;
    if (target && (stayed || inView(target))) focusView(target);
    requestAnimationFrame(() => restoreScroll(st.scrollY || 0));
  } else if (mode === 'new') {
    window.scrollTo(0, 0);
    if (!isSkeleton) focusView(view.querySelector('h1, h2'));
  }
}

function measureSticky() {
  const subnav = $('#subnav');
  const subH = getComputedStyle(subnav).position === 'sticky' ? subnav.offsetHeight : 0;
  const filters = $('#filters');
  const desktop = matchMedia('(min-width: 721px)').matches;
  const root = document.documentElement;
  // 精簡列是 fixed，不佔版面；捲動定位仍要讓出它的高度
  const miniH = $('#view .d-mini') && desktop ? parseFloat(getComputedStyle(root).getPropertyValue('--mini-h')) : 0;
  root.style.setProperty('--tabs-h', subH + 'px');
  root.style.setProperty('--sticky-h', (subH + (filters && desktop ? filters.offsetHeight : 0) + miniH + 8) + 'px');
  updateStuck();
}
function updateStuck() {
  updateToc();
  const mini = $('#view .d-mini');
  const anchor = $('#view .d-head h1, #view .rp-head h1');
  if (mini && anchor) mini.hidden = anchor.getBoundingClientRect().bottom > 0;
  const f = $('#filters');
  if (!f) return;
  const top = parseFloat(getComputedStyle(f).top) || 0;
  f.classList.toggle('is-stuck', getComputedStyle(f).position === 'sticky' && f.getBoundingClientRect().top <= top + 0.5 && window.scrollY > 0);
}
function updateToc() {
  const toc = $('#view .rp-toc');
  if (!toc || getComputedStyle(toc).display === 'none') return;
  const line = (parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0) + 8;
  const items = [...toc.querySelectorAll('[data-toc]')];
  const atEnd = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2;
  const cur = atEnd ? items.at(-1) : (items.findLast(b => document.getElementById(b.dataset.toc)?.getBoundingClientRect().top <= line) ?? items[0]);
  for (const b of items) {
    if (b === cur) b.setAttribute('aria-current', 'location');
    else b.removeAttribute('aria-current');
  }
}
window.addEventListener('resize', measureSticky);

// #main 不是路由，改網址會觸發 hashchange 而換頁；只移動焦點
$('.skip').addEventListener('click', e => { e.preventDefault(); $('#main').focus(); });

function expandReportRows(button) {
  const rows = button.closest('.rp-foot').previousElementSibling.querySelector('.rp-more-rows');
  rows.hidden = false;
  button.parentElement.remove();
  return rows;
}

// 同一份報告可在多處連到同一個 repo。
function matchingLinks(href) {
  return [...document.querySelectorAll('#view a[href]')].filter(a => a.getAttribute('href') === href);
}
document.addEventListener('click', e => {
  const a = e.target.closest('a[href^="#/"]');
  if (a && !e.defaultPrevented && !e.metaKey && !e.ctrlKey && !e.shiftKey && e.button === 0) {
    const st = entry();
    st.focusHref = a.getAttribute('href');
    st.focusIndex = matchingLinks(st.focusHref).indexOf(a);
    // scroll 事件晚於點擊才送達，先記下目前位置，返回時才回得到原處。
    st.focusY = lastScrollY = window.scrollY;
  }
}, true);

let scrollTick = false;
window.addEventListener('scroll', () => {
  lastScrollY = window.scrollY;
  if (!scrollTick) { scrollTick = true; requestAnimationFrame(() => { scrollTick = false; updateStuck(); }); }
}, { passive: true });

window.addEventListener('hashchange', e => {
  if (prevEntryId) (entryStore[prevEntryId] ||= {}).scrollY = lastScrollY;
  const prevRoute = parseRoute(new URL(e.oldURL).hash);
  if (!history.state?.id) {
    // 沒有 id 表示新的瀏覽，不是上一頁或下一頁
    history.replaceState({ id: newId(), from: { hash: prevRoute.hash, label: routeLabel(prevRoute) } }, '');
    prevEntryId = history.state.id;
    saveStore();
    render('new');
  } else {
    prevEntryId = history.state.id;
    render('restore');
  }
});

window.addEventListener('pagehide', () => { entry().scrollY = window.scrollY; saveStore(); });
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') { entry().scrollY = window.scrollY; saveStore(); } });

document.addEventListener('click', e => {
  const b = e.target.closest('button');
  if (!b) return;
  if (b.dataset.lang || b.dataset.period || b.dataset.sort || b.dataset.topic || b.hasAttribute('data-clear-filters')) {
    const r = ['tracked', 'trending', 'new', 'daily'].includes(currentRoute.name) ? { ...currentRoute } : parseRoute('#/trending');
    if (b.hasAttribute('data-clear-filters')) { r.lang = 'all'; r.topic = 'all'; }
    if (b.dataset.lang) r.lang = b.dataset.lang;
    if (b.dataset.period) r.period = b.dataset.period;
    if (b.dataset.sort) r.sort = b.dataset.sort;
    if (b.dataset.topic) r.topic = b.dataset.topic;
    if (r.name === 'tracked') entry().trackedShown = PAGE_SIZE;
    if (r.name === 'new') entry().newShown = PAGE_SIZE;
    UI.scrollToListTop();
    // 篩選寫進網址但不新增歷史紀錄，返回時直接回到上一個頁面
    history.replaceState(history.state, '', routeHash(r));
    const sel = b.hasAttribute('data-clear-filters') ? '[data-lang="all"]' : b.dataset.lang ? `[data-lang="${CSS.escape(r.lang)}"]` : b.dataset.period ? `[data-period="${r.period}"]` : b.dataset.topic ? `[data-topic="${CSS.escape(r.topic)}"]` : `[data-sort="${r.sort}"]`;
    render('update').then(() => focusView($('#filters ' + sel)));
  } else if (b.hasAttribute('data-tabs-more')) {
    tabsOpen = !tabsOpen;
    b.setAttribute('aria-expanded', String(tabsOpen));
    $('#tabs').classList.toggle('open', tabsOpen);
  } else if (b.hasAttribute('data-filters-toggle')) {
    filtersOpen = !filtersOpen;
    b.setAttribute('aria-expanded', String(filtersOpen));
    b.closest('.f-row').classList.toggle('open', filtersOpen);
  } else if (b.dataset.rkind) {
    const kind = b.dataset.rkind;
    UI.scrollToListTop();
    history.replaceState(history.state, '', '#/reports' + (kind === 'all' ? '' : '?kind=' + kind));
    render('update').then(() => focusView($(`[data-rkind="${kind}"]`)));
  } else if (b.id === 'moreBtn') {
    const first = $('#view ol.grid').children.length;
    loadMore();
    $('#view ol.grid').children[first]?.querySelector('.name a')?.focus();
  } else if (b.dataset.range) {
    entry().range = b.dataset.range;
    document.querySelectorAll('[data-range]').forEach(x => x.setAttribute('aria-pressed', x.dataset.range === b.dataset.range));
    drawCharts();
  } else if (b.dataset.toc) {
    const det = b.closest('details.rp-toc-m');
    if (det) det.open = false;
    const target = document.getElementById(b.dataset.toc);
    if (target) {
      target.setAttribute('tabindex', '-1');
      target.focus({ preventScroll: true });
      target.scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
    }
  } else if (b.hasAttribute('data-more-rows')) {
    (entry().expandedSections ||= []).push(b.closest('.rp-sec').id);
    const rows = expandReportRows(b);
    rows.rows[0]?.setAttribute('tabindex', '-1');
    rows.rows[0]?.focus();
  } else if (b.hasAttribute('data-hist-more')) {
    const hidden = [...b.closest('.block').querySelectorAll('tbody tr[hidden]')];
    hidden.forEach(r => { r.hidden = false; });
    // 按鈕會被移除，焦點移到第一列新顯示的紀錄
    hidden[0]?.setAttribute('tabindex', '-1');
    hidden[0]?.focus();
    b.parentElement.remove();
  } else if (b.hasAttribute('data-back')) {
    history.back();
  } else if (b.hasAttribute('data-retry')) {
    render('update');
  } else if (b.classList.contains('ai')) {
    const open = b.getAttribute('aria-expanded') !== 'true';
    document.querySelectorAll('.ai[aria-expanded="true"]').forEach(x => x.setAttribute('aria-expanded', 'false'));
    b.setAttribute('aria-expanded', String(open));
  }
});
document.addEventListener('click', e => {
  if (!e.target.closest('.ai, .pop')) document.querySelectorAll('.ai[aria-expanded="true"]').forEach(x => x.setAttribute('aria-expanded', 'false'));
}, true);
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') document.querySelectorAll('.ai[aria-expanded="true"]').forEach(x => x.setAttribute('aria-expanded', 'false'));
});

const MAX_RESULTS = 8;
// 名稱搜尋用 search-index；有 2 個字元以上或含中文字的詞時才載入 search-full（說明與 topics）
const newIndex = () => ({ basic: { state: 'idle', rows: null }, full: { state: 'idle', map: null } });
let idx = newIndex();
let searchCtrl = null;
// 換成新物件：重設前送出的請求回來時只寫進舊物件
function resetIndex() {
  idx = newIndex();
  dataCache.delete('search-index');
  dataCache.delete('search-full');
}

function refreshSearch() {
  resetIndex();
  // 舊請求的回應會被忽略，仍開著的搜尋需要主動重查。
  if (!$('#qPanel').hidden) searchCtrl?.notifyLoaded();
}

function indexState() {
  if (idx.basic.state === 'ready' && Date.now() - idx.basic.at >= CACHE_TTL) resetIndex();
  return idx.basic.state;
}

function loadBasic() {
  const { basic } = idx;
  if (basic.state === 'loading' || basic.state === 'ready') return;
  basic.state = 'loading';
  basic.at = Date.now();
  getData('search-index').then(rows => {
    basic.rows = rows.map(([full, lang, stars]) => ({ full, lang, stars, key: full.toLowerCase(), nameKey: (full.split('/')[1] || '').toLowerCase() }));
    basic.state = 'ready';
  }, () => { basic.state = 'error'; }).then(() => { if (basic === idx.basic) searchCtrl?.notifyLoaded(); });
}
function loadFull() {
  const { full: index } = idx;
  if (index.state !== 'idle') return;
  index.state = 'loading';
  // 每筆 [full_name, description, description_tr, topics]；原文與譯文都可搜尋
  getData('search-full').then(rows => {
    const texts = (...xs) => xs.filter(Boolean).map(x => ({ text: x, key: x.toLowerCase() }));
    index.map = new Map(rows.map(([full, desc, tr, topics]) => {
      const all = texts(tr, desc);
      return [full, { tr: tr ? all[0] : null, texts: all, topics: (topics || []).map(x => x.toLowerCase()) }];
    }));
    index.state = 'ready';
    // 使用者已移到其他結果時，保留目前的清單，下一次輸入才套用全文索引。
    if (index === idx.full && !$('#qList [aria-selected="true"]')?.previousElementSibling) searchCtrl?.notifyLoaded();
  }, () => { index.state = 'idle'; }); // 失敗時只用名稱搜尋，下次輸入再試
}
// 命中範圍可能跨過 owner 與名稱之間的 /，所以在全名上比對，再依兩段切開標記
function highlightRepo(full, terms) {
  const cut = full.indexOf('/') + 1;
  const words = terms.filter(Boolean).sort((a, b) => b.length - a.length);
  const ranges = [];
  if (words.length) {
    const re = new RegExp(words.map(w => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|'), 'giu');
    for (let m; (m = re.exec(full)) && m[0];) ranges.push([m.index, m.index + m[0].length]);
  }
  const part = (from, to) => {
    let out = '', at = from;
    for (const [s, e] of ranges) {
      const lo = Math.max(s, at), hi = Math.min(e, to);
      if (lo >= hi) continue;
      out += esc(full.slice(at, lo)) + '<mark>' + esc(full.slice(lo, hi)) + '</mark>';
      at = hi;
    }
    return out + esc(full.slice(at, to));
  };
  return `<span class="own">${part(0, cut)}</span>${part(cut, full.length)}`;
}

searchCtrl = UI.createSearch({
  root: $('.search'),
  input: $('#q'),
  panel: $('#qPanel'),
  listEl: $('#qList'),
  footEl: $('#qFoot'),
  clearBtn: $('#qClear'),
  kbdEl: $('.search .kbd'),
  loadIndex: loadBasic,
  getState: indexState,
  resetIndex,
  maxResults: MAX_RESULTS,
  openHref: href => { location.hash = href; },
  t,
  liveEl: $('#live'),
  search: terms => {
    const wantFull = terms.some(w => w.length >= 2 || UI.isCjk(w));
    if (wantFull) loadFull();
    const full = idx.full.map;
    // 每個詞取符合的最高一級：名稱開頭 > 全名包含 > topic 完全相同 > 說明包含；
    // 所有詞都要符合，整筆依各詞中最低的一級排序，同級依總 star
    const scored = [];
    for (const r of idx.basic.rows) {
      const f = full && wantFull ? full.get(r.full) : null;
      let worst = -1, snip = '';
      let ok = true;
      for (const term of terms) {
        let s = -1;
        if (r.nameKey.startsWith(term)) s = 0;
        else if (r.key.includes(term)) s = 1;
        else if (f && (term.length >= 2 || UI.isCjk(term))) {
          if (f.topics.includes(term)) { s = 2; if (!snip) snip = '#' + esc(term); }
          else {
            // 先比對譯文再比對原文，片段顯示命中的那一段；譯文片段標上翻譯語言
            const hit = f.texts.find(x => x.key.includes(term));
            if (hit) {
              s = 3;
              if (!snip) snip = hit === f.tr && META?.translation_lang ? `<span lang="${esc(META.translation_lang)}">${UI.snippet(hit.text, terms)}</span>` : UI.snippet(hit.text, terms);
            }
          }
        }
        if (s < 0) { ok = false; break; }
        if (s > worst) worst = s;
      }
      if (ok) scored.push({ r, score: worst, snip });
    }
    scored.sort((a, b) => a.score - b.score || b.r.stars - a.r.stars);
    return scored;
  },
  renderItem: ({ r, snip }, i, isActive, terms) => `<li class="dd-item" role="option" id="opt${i}" aria-selected="${isActive}" data-full="${esc(r.full)}">
    <a class="dd-link" href="${repoHref(r.full)}" tabindex="-1">
      <span class="dd-name">${highlightRepo(r.full, terms)}</span><span class="dd-star">★ ${fmt(r.stars)}</span>
      <span class="dd-meta">${langHtml(r.lang)}</span>${snip ? `<span class="dd-snip">${snip}</span>` : ''}
    </a></li>`,
  renderFooter: ({ total, shown, raw, maxResults }) => (!shown
    ? `<div class="dd-empty">${esc(t('search.none', { q: raw }))}</div>`
    : `<div class="dd-foot">${t(total === 1 ? 'search.countOne' : 'search.count', { n: fmt(total) })}${total > maxResults ? t('search.first', { m: maxResults }) : ''}${t('search.hint')}</div>`),
});

UI.applyStaticText(t);
UI.initTheme({ storageKey: 'starstrata-theme', btn: $('#themeBtn'), t, liveEl: $('#live'), icons: ICON, themes: THEMES });
if (!history.state?.id) history.replaceState({ id: newId(), from: null }, '');
prevEntryId = history.state.id;
render('init');
