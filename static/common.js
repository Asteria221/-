const $ = (s, r = document) => r.querySelector(s);
const fmt = (n, d = 1) => (n == null || isNaN(n) ? '—' : Number(n).toLocaleString('zh-TW', {minimumFractionDigits: d, maximumFractionDigits: d}));
const LS = 'sdg7b1.payload.v1';

const SRC_LABEL = {irena: 'IRENA（9 國容量）', tw_cap: '能源署（台灣容量）', wb: '世界銀行（9 國人口）', tw_pop: '內政部（台灣人口）'};
const STATE_TXT = {ok: '已取得', stale: '來源暫時連不上，沿用上次成功資料', unavailable: '暫時無法取得', loading: '載入中'};

function statusHTML(D) {
  return Object.entries(D.status || {}).map(([k, s]) => {
    const st = s.state || 'loading';
    const when = s.fetched ? ' · ' + s.fetched.slice(0, 10) : '';
    const tip = (s.msg || '') + (s.table ? ' 資料表：' + s.table : '');
    return `<span class="chip-s ${st}" title="${tip.replace(/"/g, '')}"><span class="dot"></span>${SRC_LABEL[k] || k}：${STATE_TXT[st] || st}${when}</span>`;
  }).join('');
}

// 先用瀏覽器本機快取立即畫面，再背景更新
async function boot(render) {
  let shown = null;
  try {
    const c = JSON.parse(localStorage.getItem(LS) || 'null');
    if (c && c.ready) { shown = c.updated; render(c, true); }
  } catch (e) {}
  for (;;) {
    let j = null;
    try { j = await (await fetch('/api/data')).json(); } catch (e) {}
    if (j && j.ready) {
      try { localStorage.setItem(LS, JSON.stringify(j)); } catch (e) {}
      if (j.updated !== shown) render(j, false);
      // 台灣人口在背景補抓時，稍後自動更新一次
      if ((j.status.tw_pop || {}).state === 'loading' || !(j.status.tw_pop || {}).fetched) {
        setTimeout(async () => {
          try { const k = await (await fetch('/api/data')).json(); if (k.ready && k.updated !== j.updated) { localStorage.setItem(LS, JSON.stringify(k)); render(k, false); } } catch (e) {}
        }, 25000);
      }
      return;
    }
    const m = $('#loadmsg'); if (m && j) m.textContent = j.message || '載入中…';
    await new Promise(r => setTimeout(r, 2500));
  }
}

function calc(D, code, y) {
  const r = (D.data[code] || {})[y];
  if (!r || !r.cap || !Object.keys(r.cap).length) return null;
  const by = {}; let ren = 0, non = 0, mix = 0;
  for (const t of D.techs) {
    const v = r.cap[t.key]; if (v == null) continue;
    by[t.key] = v;
    if (t.cat === 'ren') ren += v; else if (t.cat === 'non') non += v; else mix += v;
  }
  const total = ren + non + mix, pop = r.pop || null;
  const g = {};
  for (const t of D.techs) if (by[t.key] != null) g[t.group] = (g[t.group] || 0) + by[t.key];
  return {r, by, g, ren, non, mix, total, pop, wpc: pop ? ren * 1e6 / pop : null, rs: total ? ren / total * 100 : null, ns: total ? non / total * 100 : null};
}
const perCap = (mw, pop) => (pop ? mw * 1e6 / pop : null);
const zhOf = (D, code) => D.countries.find(c => c.code === code).zh;

function chartDefaults() {
  Chart.defaults.font.family = '"Noto Sans TC","PingFang TC","Microsoft JhengHei",sans-serif';
  Chart.defaults.font.size = 15;
  Chart.defaults.color = '#4A382C';
  Chart.defaults.animation.duration = 350;
}
const CH = {};
function mk(id, cfg) {
  if (CH[id]) CH[id].destroy();
  CH[id] = new Chart(document.getElementById(id), cfg);
  return CH[id];
}
function whenChart(fn) {
  if (window.Chart) return fn();
  const t = setInterval(() => { if (window.Chart) { clearInterval(t); fn(); } }, 60);
}
