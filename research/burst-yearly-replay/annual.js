// Loaded in the chart controller's scope. The two earlier years share one account.
const yearColumns = [
  ['label', 'Strategy'], ['rate', 'Avg/yr'], ['worst', 'Worst DD'], ['calmar', 'Calmar'],
  ['2022', '2022'], ['2023', '2023'], ['2024', '2024'], ['2025', '2025'], ['2026', '2026'],
  ['wins', 'Tests'], ['loss', 'Loss mo.']
];
const yearDates = {
  2022: 'Original CV only',
  2023: 'Jan 1, 2023 – Jan 1, 2024',
  2024: 'Jan 1 – Dec 1, 2024',
  2025: 'Jan 13 – Dec 14, 2025',
  2026: 'Dec 14, 2025 – Dec 9, 2026'
};
const daysByYear = {2022:365, 2023:365, 2024:335, 2025:335, 2026:360};
const firstYear = w => [2023,2025,2026][w];
const yearWindow = y => ({2023:0,2024:0,2025:1,2026:2})[y];
const boundary = 365 * 288;
let activeYear = 2026;
const escapeText = s => String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');

function annualScore(item) {
  const a = score(item);
  const mark = data.firstYearEquity[item.rule][scenario];
  const rate = 100 * (Math.pow((1+a.a/100)*(1+a.b/100)*(1+a.c/100),365/1395)-1);
  const worst = Math.min(a.d,a.e,a.f);
  return {...a, 2022:null, 2023:mark/10-100, 2024:100*((1000+10*a.a)/mark-1),
    2025:a.b, 2026:a.c, rate, worst, calmar:rate/Math.abs(worst)};
}

function cvScore(a) {
  return {id:-1, cv:true, label:a.label, rule:a.rule, rate:a.c5_5bp, worst:a.wdd5, calmar:a.cal5_5bp,
    2022:a.y22_OOS, 2023:a.y23, 2024:a.y24, 2025:a.y25, 2026:a.y26};
}

function yearRow(a, base, delta) {
  const selected = a.id === id;
  const source = a.cv ? 'Original CV ↗' : a.id ? 'Forward' : 'HistGB proxy';
  const cells = yearColumns.map(([key]) => {
    if (key === 'label') return `<td><button class="name" title="${escapeText(a.rule)}">${escapeText(a.label)}</button>
      <span class="minor">${source} · ${portfolio(a)}</span></td>`;
    if (key === 'wins' || key === 'loss') {
      return '<td>'+(a.cv || (key==='wins' && !a.id) ? '—' : a[key]+(key==='wins'?' / 15':' / 43'))+'</td>';
    }
    if (a[key] == null) return '<td class="missing" title="No 2022 forward test">—</td>';
    const diff = delta && a.id > 0;
    const value = diff ? a[key]-base[key] : a[key];
    const cell = key === 'calmar' ? (diff ? sign(value) : fmt(value)) : diff ? points(value) : paint(value);
    if (!yearDates[key]) return '<td>'+cell+'</td>';
    return `<td class="yr-cell${selected && +key===activeYear?' yr-sel':''}" data-year="${key}">
      <button title="${yearDates[key]}" aria-label="${escapeText(a.label)} · ${key} · ${pct(a[key])}">${cell}</button></td>`;
  });
  return `<tr class="${a.cv?'cv':selected?'selected':''}" data-id="${a.id}" data-rule="${escapeText(a.rule)}">${cells.join('')}</tr>`;
}

function table(reset=false) {
  const delta = $('delta').checked;
  const cvAvailable = scenario === 0 && metric() === 'dd' && !delta;
  const cvOption = $('eligible').querySelector('option[value="cv"]');
  cvOption.disabled = !cvAvailable;
  if (!cvAvailable && $('eligible').value === 'cv') $('eligible').value = 'all';
  const filter = $('eligible').value;
  const query = $('find').value.trim().toLowerCase();
  const base = annualScore(data.items[0]);
  const filtered = data.items.map(annualScore);
  if (cvAvailable) filtered.push(...data.cv.map(cvScore));
  rows = filtered.filter(a => {
    if (filter === 'forward' && a.cv || filter === 'cv' && !a.cv) return false;
    if (filter === 'six' && !a.six || filter === 'robust' && a.wins !== 15) return false;
    return (a.label+' '+a.rule).toLowerCase().includes(query);
  });
  rows.sort((a,b) => {
    if (!a.id || !b.id) return Number(!b.id) - Number(!a.id);
    if (a[order]==null || b[order]==null) return Number(a[order]==null)-Number(b[order]==null);
    const diff = order==='label' ? a.label.localeCompare(b.label) : a[order]-b[order];
    return dir*diff || a.id-b.id;
  });
  $('count').textContent = rows.length;
  $('criteria').textContent = data.items.length+' forward rows including the benchmark · ' +
    (cvAvailable ? data.cv.length+' original CV rows with different training and drawdown methods' :
      'Original CV rows require the default fees, delay, range drawdown and absolute returns');
  $('rank').tHead.innerHTML = '<tr>'+yearColumns.map(([key,label]) => {
    const sort = key===order ? (dir>0?'ascending':'descending') : 'none';
    const note = yearDates[key] ? '<small>'+daysByYear[key]+'d</small>' : '';
    return `<th aria-sort="${sort}"><button data-key="${key}" title="${yearDates[key]||label}">${label}${key===order?(dir>0?' ↑':' ↓'):''}${note}</button></th>`;
  }).join('')+'</tr>';
  $('rank').tBodies[0].innerHTML = rows.map(a=>yearRow(a,base,delta)).join('') ||
    `<tr><td class="empty" colspan="${yearColumns.length}">No matches. Clear the search or change the strategy group.</td></tr>`;
  $('rankFoot').textContent = 'Select a year to replay it. The 2026 window starts Dec 14, 2025. A dash means no matching test.' +
    (delta ? ' The proxy stays in absolute units. Other rows show differences.' : '');
  if (reset) $('ranking').scrollTop = 0;
}

function initAnnual(params) {
  order = '2026';
  const yr = Number(params.get('year'));
  if (yearWindow(yr) !== undefined) {
    activeYear = yr;
    win = yearWindow(yr);
    $('window').selectedIndex = win;
  } else activeYear = firstYear(win);
  html('dates',Object.entries(yearDates).map(([year,caption])=>`<span><b>${year}</b> · ${caption}</span>`).join(''));
  $('find').oninput = () => table(true);
  $('rank').onclick = e => {
    const header = e.target.closest('button[data-key]');
    if (header) {
      const key = header.dataset.key;
      dir = key===order ? -dir : ['label','loss'].includes(key) ? 1 : -1;
      order=key;
      table(true);
      return;
    }
    const row = e.target.closest('tr[data-id]');
    if (!row || e.target.closest('.missing')) return;
    const year = Number(e.target.closest('[data-year]')?.dataset.year) || activeYear;
    if (row.classList.contains('cv')) {
      location.assign('/cv?'+new URLSearchParams({rule:row.dataset.rule,year})+'#tblSum');
      return;
    }
    activeYear = year;
    id = Number(row.dataset.id);
    win = yearWindow(year);
    $('window').selectedIndex = win;
    periodPick = -1;
    table();
    load();
    $('chart').scrollIntoView({block:'start'});
  };
}

function syncYear() {
  if (yearWindow(activeYear) !== win) {
    activeYear = firstYear(win);
    table();
  }
  $('chart').classList.add('loading');
  $('periodReturn').textContent = 'Loading '+activeYear+' replay…';
  $('ledger').tBodies[0].replaceChildren();
  for (const name of ['history','tally','distTitle','distribution','distText','detail']) html(name,'');
  $('windowsLink').href = '/windows?'+new URLSearchParams({s:id,w:win,e:scenario,c:coin,risk:metric()});
}

function chooseOlderYear() {
  // The anchored 30-day periods can straddle New Year. Use the year of the start.
  const at = Date.parse(data.axis[periodPick][0].replace(' ','T')+':00+09:00');
  const year = at < (z.start+boundary*5)*60000 ? 2023 : 2024;
  if (activeYear !== year) {
    activeYear = year;
    const url = new URL(location.href);
    url.searchParams.set('year',year);
    history.replaceState(null,'',url);
    table();
    verifyYear();
  }
}

function yearBounds() {
  return [activeYear===2024 ? boundary : 0, activeYear===2023 ? boundary : len()];
}

function verifyYear() {
  const [start,end] = yearBounds();
  const eqAt = t => t===0 ? z.equity[0] : t===len() ? z.stop : z.equity[1+(t-z.first)/12];
  const before = eqAt(start), after = eqAt(end), net = annualScore(current())[activeYear];
  if (!(Math.abs(100*(after/before-1)-net)<0.0001)) throw Error('Year-end equity mismatch');
  const time = t => stamp(z.start+t*5);
  html('periodReturn',`<b>${activeYear} · ${paint(net)}</b><span>${fmt(before)} → ${fmt(after)} USDT</span>
    <span class="sub">${time(start)} – ${time(end)} KST</span><button id="yearView">Fit year</button>`);
  $('yearView').onclick = showYear;
  $('chart').classList.remove('loading');
}

function showYear() {
  selection = -1;
  periodPick = -1;
  periodsUI();
  zoomDays = win===0 ? -1 : 0;
  range(...yearBounds());
}
