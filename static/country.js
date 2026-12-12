const CODE = document.body.dataset.code;
let D, year;

function render(data) {
  const first = !D;
  D = data;
  $('#loading').hidden = true; $('#app').hidden = false;
  $('#status').innerHTML = statusHTML(D);
  const avail = D.years.filter(y => calc(D, CODE, y));
  if (!avail.length) {
    $('#notice').innerHTML = '<div class="msg">目前來源沒有這個國家的容量資料。</div>';
    return;
  }
  const q = new URLSearchParams(location.search).get('year');
  if (first) year = avail.includes(q) ? q : ([...avail].reverse().find(y => (calc(D, CODE, y) || {}).pop) || avail[avail.length - 1]);
  if (!avail.includes(year)) year = avail[avail.length - 1];
  $('#year').innerHTML = [...avail].reverse().map(y => `<option>${y}</option>`).join('');
  $('#year').value = year;
  $('#year').onchange = e => { year = e.target.value; history.replaceState(null, '', `?year=${year}`); draw(); };
  $('#exp').href = `/export.xlsx?countries=${CODE}&all=1`;
  whenChart(() => { chartDefaults(); draw(); });
}

function pie(id, legendId, items, total) {
  items = items.filter(i => i.mw > 0);
  if (!items.length) {
    if (CH[id]) { CH[id].destroy(); delete CH[id]; }
    $(legendId).innerHTML = '<li>此年度無資料</li>';
    return;
  }
  mk(id, {type: 'pie',
    data: {labels: items.map(i => i.name), datasets: [{data: items.map(i => i.mw), backgroundColor: items.map(i => i.color), borderColor: '#FFFBF5', borderWidth: 2}]},
    options: {responsive: true, plugins: {legend: {display: false},
      tooltip: {callbacks: {label: c => `${c.label}：${fmt(c.parsed, 0)} MW（${fmt(c.parsed / total * 100)}%）`}}}}});
  $(legendId).innerHTML = items.map(i => `<li><i style="background:${i.color}"></i><span class="nm">${i.name}</span><span class="mw">${fmt(i.mw, 0)} MW</span><span class="pc">${fmt(i.mw / total * 100)}%</span></li>`).join('');
}

function draw() {
  const k = calc(D, CODE, year);
  const gcol = Object.fromEntries(D.groups.map(g => [g.key, g.color]));
  const card = (l, v, n) => `<div class="kpi"><div class="l">${l}</div><div class="v">${v}</div><div class="n">${n}</div></div>`;
  $('#kpis').innerHTML =
    card('人均再生能源裝置容量', k.wpc != null ? fmt(k.wpc) + ' W/人' : '—', k.pop ? '' : `${year} 年人口資料尚未取得`) +
    card('再生能源裝置容量', fmt(k.ren, 0) + ' MW', `占總裝置容量 ${fmt(k.rs)}%`) +
    card('非再生能源裝置容量', fmt(k.non, 0) + ' MW', `占總裝置容量 ${fmt(k.ns)}%`) +
    card('人口', k.pop ? fmt(k.pop, 0) : '—', `${k.r.pop_src || '—'}　容量來源：${k.r.cap_src || '—'}`);

  const s1 = [{name: '再生能源', mw: k.ren, color: '#C98F55'}, {name: '非再生能源', mw: k.non, color: '#6B5648'}];
  if (k.mix) s1.push({name: '混合式水力（IRENA 另列）', mw: k.mix, color: '#C9B79C'});
  pie('p1', '#l1', s1, k.total);

  const listBy = cat => D.techs.filter(t => t.cat === cat && k.by[t.key] != null).map(t => ({name: t.zh, mw: k.by[t.key], color: gcol[t.group], key: t.key, group: t.group}));
  // 同一群組有多個子類時，以明度略微區分
  const shade = (items) => { const seen = {}; return items.map(i => { const n = seen[i.group] = (seen[i.group] || 0) + 1; return {...i, color: n > 1 ? lighten(i.color, (n - 1) * 0.22) : i.color}; }); };
  const ren = shade(listBy('ren')), non = shade(listBy('non'));
  pie('p2', '#l2', ren, k.ren);
  pie('p3', '#l3', non, k.non);

  const det = [...ren.map(i => ({...i, cat: '再生', t: k.ren})), ...non.map(i => ({...i, cat: '非再生', t: k.non}))];
  $('#tDet').innerHTML = '<thead><tr><th>能源別</th><th>類別</th><th>裝置容量 MW</th><th>人均 W/人</th><th>占類別 %</th><th>占總裝置容量 %</th></tr></thead><tbody>' +
    det.sort((a, b) => b.mw - a.mw).map(i => `<tr><td>${i.name}</td><td>${i.cat}</td><td>${fmt(i.mw, 1)}</td><td>${k.pop ? fmt(perCap(i.mw, k.pop)) : '—'}</td><td>${fmt(i.mw / i.t * 100)}</td><td>${fmt(i.mw / k.total * 100)}</td></tr>`).join('') + '</tbody>';

  // 歷年趨勢
  const ys = D.years.filter(y => { const c = calc(D, CODE, y); return c && c.pop; });
  const ag = D.groups.filter(g => g.cat === 'ren' && ys.some(y => (calc(D, CODE, y).g[g.key] || 0) > 0));
  if (!ys.length) { if (CH.cTrend) CH.cTrend.destroy(); return; }
  mk('cTrend', {type: 'bar',
    data: {labels: ys, datasets: ag.map(g => ({label: g.zh, backgroundColor: g.color, data: ys.map(y => { const c = calc(D, CODE, y); return perCap(c.g[g.key] || 0, c.pop); })}))},
    options: {responsive: true, aspectRatio: 2.1, scales: {x: {stacked: true}, y: {stacked: true, title: {display: true, text: 'W/人'}}},
      plugins: {legend: {position: 'bottom'}, tooltip: {callbacks: {label: c => `${c.dataset.label}：${fmt(c.parsed.y)} W/人`}}}}});
}

function lighten(hex, f) {
  const n = parseInt(hex.slice(1), 16), c = s => Math.round(((n >> s) & 255) + (255 - ((n >> s) & 255)) * f);
  return `rgb(${c(16)},${c(8)},${c(0)})`;
}

boot(render);
