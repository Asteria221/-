let D, sel = new Set(), year, cmpGroup = 'solar';

function pickYear() {
  const n = y => D.countries.filter(c => { const k = calc(D, c.code, y); return k && k.pop; }).length;
  const ys = [...D.years].reverse();
  const best = Math.max(...ys.map(n));
  return ys.find(y => n(y) === best);
}

function render(data, fromCache) {
  const first = !D;
  D = data;
  $('#loading').hidden = true; $('#app').hidden = false;
  $('#status').innerHTML = statusHTML(D);
  if (first) {
    const saved = JSON.parse(localStorage.getItem('sdg7b1.sel') || 'null');
    sel = new Set((saved && saved.length ? saved : D.countries.map(c => c.code)));
    year = pickYear();
    wire();
  }
  const ys = $('#year');
  ys.innerHTML = [...D.years].reverse().map(y => `<option value="${y}">${y}</option>`).join('');
  if (!D.years.includes(year)) year = pickYear();
  ys.value = year;
  drawChips(); whenChart(() => { chartDefaults(); draw(); });
}

function wire() {
  $('#year').onchange = e => { year = e.target.value; draw(); };
  $('#all').onclick = () => { sel = new Set(D.countries.map(c => c.code)); drawChips(); draw(); };
  $('#none').onclick = () => { sel = new Set(); drawChips(); draw(); };
  $('#imp').onchange = async e => {
    const f = e.target.files[0]; if (!f) return;
    const fd = new FormData(); fd.append('file', f);
    $('#impmsg').innerHTML = '<div class="msg">匯入中…</div>';
    try {
      const j = await (await fetch('/import', {method: 'POST', body: fd})).json();
      $('#impmsg').innerHTML = `<div class="msg">${j.ok ? `匯入完成：容量 ${j.cap_rows} 筆、人口 ${j.pop_rows} 筆（標示為「Excel 匯入」，優先於線上資料）。${(j.warnings || []).join('、')}` : j.message}</div>`;
      if (j.ok) { const k = await (await fetch('/api/data')).json(); if (k.ready) { localStorage.setItem(LS, JSON.stringify(k)); render(k); } }
    } catch (err) { $('#impmsg').innerHTML = '<div class="msg">匯入未完成，請稍後再試。</div>'; }
    e.target.value = '';
  };
}

function drawChips() {
  $('#chips').innerHTML = D.countries.map(c => `<button class="chip ${sel.has(c.code) ? 'on' : ''}" data-c="${c.code}">${c.zh}</button>`).join('');
  document.querySelectorAll('.chip').forEach(b => b.onclick = () => {
    sel.has(b.dataset.c) ? sel.delete(b.dataset.c) : sel.add(b.dataset.c);
    drawChips(); draw();
  });
  localStorage.setItem('sdg7b1.sel', JSON.stringify([...sel]));
}

const renG = () => D.groups.filter(g => g.cat === 'ren');
const nonG = () => D.groups.filter(g => g.cat === 'non');

function rows() {
  const out = [], missing = [];
  for (const c of D.countries) {
    if (!sel.has(c.code)) continue;
    const k = calc(D, c.code, year);
    if (!k) { missing.push(c.zh + '（無容量資料）'); continue; }
    out.push({c, k});
  }
  return {out, missing};
}

function draw() {
  const {out, missing} = rows();
  const q = [...sel].join(',');
  $('#exp').href = `/export.xlsx?countries=${q}&year=${year}`;
  $('#expall').href = `/export.xlsx?countries=${q}&all=1`;
  kpis(out, missing);
  const withPop = out.filter(r => r.k.pop).sort((a, b) => b.k.wpc - a.k.wpc);

  // 1) 分段堆疊
  const act = renG().filter(g => withPop.some(r => (r.k.g[g.key] || 0) > 0));
  mk('cStack', {type: 'bar',
    data: {labels: withPop.map(r => r.c.zh), datasets: act.map(g => ({label: g.zh, backgroundColor: g.color, data: withPop.map(r => perCap(r.k.g[g.key] || 0, r.k.pop))}))},
    options: {indexAxis: 'y', responsive: true, aspectRatio: Math.max(1.3, 3.2 - withPop.length * 0.18),
      scales: {x: {stacked: true, title: {display: true, text: 'W/人'}}, y: {stacked: true, ticks: {font: {size: 16}}}},
      plugins: {legend: {position: 'bottom', labels: {font: {size: 15}}}, tooltip: {callbacks: {label: c => `${c.dataset.label}：${fmt(c.parsed.x)} W/人`}}}}});

  // 2) 單一能源別
  $('#tabs').innerHTML = renG().map(g => `<button class="tab ${g.key === cmpGroup ? 'on' : ''}" data-g="${g.key}">${g.zh}</button>`).join('');
  document.querySelectorAll('.tab').forEach(b => b.onclick = () => { cmpGroup = b.dataset.g; draw(); });
  const G = D.groups.find(g => g.key === cmpGroup);
  const cmp = withPop.map(r => ({n: r.c.zh, v: perCap(r.k.g[cmpGroup] || 0, r.k.pop), has: r.k.g[cmpGroup] != null})).sort((a, b) => b.v - a.v);
  mk('cCmp', {type: 'bar',
    data: {labels: cmp.map(x => x.n), datasets: [{label: G.zh + '（W/人）', backgroundColor: G.color, data: cmp.map(x => x.v)}]},
    options: {responsive: true, aspectRatio: 2.2, scales: {y: {title: {display: true, text: 'W/人'}, beginAtZero: true}},
      plugins: {legend: {display: false}, tooltip: {callbacks: {label: c => `${G.zh}：${fmt(c.parsed.y)} W/人`}}}}});

  // 3) 再生分項表
  const rg = renG();
  $('#tRen').innerHTML = `<thead><tr><th>國家</th><th>人口</th><th>再生合計 W/人</th>${rg.map(g => `<th>${g.zh} W/人</th>`).join('')}</tr></thead><tbody>` +
    out.map(({c, k}) => `<tr><td><a href="/country/${c.code}?year=${year}">${c.zh}</a></td><td>${k.pop ? fmt(k.pop, 0) : '—'}</td><td><b>${fmt(k.wpc)}</b></td>${rg.map(g => `<td>${k.g[g.key] != null ? fmt(perCap(k.g[g.key], k.pop)) : '—'}</td>`).join('')}</tr>`).join('') + '</tbody>';
  const noPop = out.filter(r => !r.k.pop).map(r => r.c.zh);
  $('#nRen').textContent = (noPop.length ? `${noPop.join('、')}：${year} 年人口資料尚未取得，無法計算人均值。` : '') + (missing.length ? ' ' + missing.join('、') + '。' : '') + ' 「—」表示該來源沒有該項統計。';

  // 4) 非再生與占比
  mk('cShare', {type: 'bar',
    data: {labels: out.map(r => r.c.zh), datasets: [
      {label: '再生能源', backgroundColor: '#C98F55', data: out.map(r => r.k.rs)},
      {label: '非再生能源', backgroundColor: '#6B5648', data: out.map(r => r.k.ns)},
      ...(out.some(r => r.k.mix) ? [{label: '混合式水力（IRENA 另列）', backgroundColor: '#C9B79C', data: out.map(r => r.k.total ? r.k.mix / r.k.total * 100 : 0)}] : [])]},
    options: {indexAxis: 'y', responsive: true, aspectRatio: Math.max(1.3, 3.2 - out.length * 0.18),
      scales: {x: {stacked: true, max: 100, title: {display: true, text: '占總裝置容量 %'}}, y: {stacked: true, ticks: {font: {size: 16}}}},
      plugins: {legend: {position: 'bottom'}, tooltip: {callbacks: {label: c => `${c.dataset.label}：${fmt(c.parsed.x)}%`}}}}});
  const ng = nonG();
  $('#tNon').innerHTML = `<thead><tr><th>國家</th><th>非再生 MW</th><th>非再生 W/人</th><th>再生占比</th><th>非再生占比</th>${ng.map(g => `<th>${g.zh} 占比</th>`).join('')}</tr></thead><tbody>` +
    out.map(({c, k}) => `<tr><td>${c.zh}</td><td>${fmt(k.non, 0)}</td><td>${k.pop ? fmt(perCap(k.non, k.pop)) : '—'}</td><td>${fmt(k.rs)}%</td><td><b>${fmt(k.ns)}%</b></td>${ng.map(g => `<td>${k.g[g.key] != null ? fmt(k.g[g.key] / k.total * 100) + '%' : '—'}</td>`).join('')}</tr>`).join('') + '</tbody>';

  // 5) 國家卡片
  $('#cards').innerHTML = D.countries.map(c => {
    const k = calc(D, c.code, year);
    return `<a class="ccard" href="/country/${c.code}?year=${year}"><b>${c.zh}</b><span>${c.en}</span><em>${k && k.wpc != null ? fmt(k.wpc) + ' W/人' : '—'}</em><span>查看詳細資料與圓餅圖 →</span></a>`;
  }).join('');
}

function kpis(out, missing) {
  const w = out.filter(r => r.k.wpc != null).sort((a, b) => b.k.wpc - a.k.wpc);
  const card = (l, v, n) => `<div class="kpi"><div class="l">${l}</div><div class="v">${v}</div><div class="n">${n}</div></div>`;
  $('#kpis').innerHTML =
    card('已選國家', `${sel.size} 國`, `${year} 年有容量資料：${out.length} 國`) +
    (w.length ? card('人均再生容量最高', fmt(w[0].k.wpc) + ' W/人', w[0].c.zh) + card('人均再生容量最低', fmt(w[w.length - 1].k.wpc) + ' W/人', w[w.length - 1].c.zh) : card('人均再生容量', '—', '所選國家該年缺人口資料')) +
    card('資料更新', D.updated.slice(0, 10), '伺服器最後整併時間（UTC）');
}

boot(render);
