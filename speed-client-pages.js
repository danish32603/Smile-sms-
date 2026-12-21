/* ═══════════════════════════════════════════════════════════════
   SmileSMS — CLIENT pages. Requires speed-kit.js
   ═══════════════════════════════════════════════════════════════ */

let ZY_RANGES = [], ZY_NUMROWS = [], ZY_TESTNUMS = [];

/* ═══ MY SMS NUMBERS ════════════════════════════════════════ */
async function pgMyNumbers() {
  const c = document.getElementById('page-content');
  zyCrumb(['My SMS Numbers']);
  c.innerHTML = `<div class="zy-intro">Here you can see numbers assigned to your account. You can make traffic on these numbers and see stats on them.</div>
    <div class="zy-intro">Abbrevations : SD - SMS Daily, SW - SMS Weekly</div>
    <div class="zy-panel">
      <div class="zy-panel-head">My SMS Numbers
        <div class="zy-head-acts">
          ${zyS2('num-range', 'Select Range', [], zyNumFilter)}
          <button class="zy-act zy-act-red zy-act-wide" onclick="zyNumFilter()">Filter</button>
        </div>
      </div>
      <div class="zy-panel-body"><div class="zy-loading">Loading…</div></div>
    </div>`;

  const [nums, ranges] = await Promise.all([
    apiFetch(`/api/numbers?client_id=${CLIENT_ID}&limit=100000`),
    apiFetch('/api/numbers/sms-ranges')
  ]);
  ZY_RANGES = zyList(ranges);
  ZY_S2['num-range'].items = ZY_RANGES.map(r => r.name || r.country || '');

  ZY_NUMROWS = zyList(nums).map(n => [
    n.range || `${n.country || ''} ${n.provider || ''}`.trim(),
    n.prefix || '',
    n.number || '',
    n.payterm || 'Weekly',
    { v: n.payout ?? '', h: n.payout != null ? `$ ${n.payout}` : '' },
    { v: '', h: `SD : <b>${n.sms_daily || 0}</b> | SW : <b>${n.sms_weekly || 0}</b>` }
  ]);
  c.querySelector('.zy-panel-body').innerHTML = zyDT2('dt-numbers', {
    cols: ['Range', 'Prefix', 'Number', 'My Payterm', 'My Payout', 'Limits'], rows: ZY_NUMROWS });
  zy2Render('dt-numbers');
}
function zyNumFilter() {
  const q = zyS2Value('num-range').toLowerCase();
  const t = ZYT2['dt-numbers']; if (!t) return;
  t.rows = q ? ZY_NUMROWS.filter(r => String(zyCell2(r[0]).v).toLowerCase().includes(q)) : ZY_NUMROWS;
  t.page = 1; zy2Render('dt-numbers');
}

/* ═══ SMS CDR STATS ═════════════════════════════════════════ */
async function pgMySms() {
  const c = document.getElementById('page-content');
  zyCrumb(['SMS CDR Stats']);
  c.innerHTML = `<div class="zy-intro">Here You can view all the sms stats.</div>
    <div class="zy-filterbox">
      <input class="zy-fb-input" id="rp-from" value="${zyToday()} 00:00:00">
      <input class="zy-fb-input" id="rp-to" value="${zyToday()} 23:59:59">
      <select class="zy-fb-input" id="rp-range"><option value="">Filter Range</option></select>
      <input class="zy-fb-input" id="rp-num" placeholder="Search Number">
      <input class="zy-fb-input" id="rp-cli" placeholder="Search CLI">
      <div class="zy-groupby"><b>Group By :</b>
        ${['Date', 'Month', 'Range', 'Number', 'CLI'].map(g =>
          `<label><input type="checkbox" value="${g.toLowerCase()}"> ${g}</label>`).join('')}
      </div>
      <div class="zy-fb-btns">
        <button class="zy-btn-orange" onclick="zy2Export('dt-cdr','csv')">Export Report</button>
        <button class="zy-btn-blue" onclick="pgMySmsLoad()">Show Report</button>
      </div>
    </div>
    <div class="zy-panel"><div class="zy-panel-head">SMS CDR Reports &amp; Stats</div>
      <div class="zy-panel-body" id="rp-body"><div class="zy-loading">Loading…</div></div></div>`;
  const ranges = zyList(await apiFetch('/api/numbers/sms-ranges'));
  ZY_RANGES = ranges;
  document.getElementById('rp-range').innerHTML = `<option value="">Filter Range</option>` +
    ranges.map(r => `<option value="${r.id}">${zyEsc(r.name || r.country)}</option>`).join('');
  pgMySmsLoad();
}
async function pgMySmsLoad() {
  const body = document.getElementById('rp-body');
  body.innerHTML = `<div class="zy-loading">Loading…</div>`;
  const num = (document.getElementById('rp-num') || {}).value || '';
  const cli = (document.getElementById('rp-cli') || {}).value || '';
  const data = zyList(await apiFetch(`/api/sms/logs?client_id=${CLIENT_ID}&limit=500`))
    .filter(s => zyInRange('rp', s.timestamp))
    .filter(s => !num || String(s.number || '').includes(num))
    .filter(s => !cli || String(s.cli || s.app || '').toLowerCase().includes(cli.toLowerCase()));
  const rows = data.map(s => [
      zyDateOnly(s.timestamp), s.range || `${s.country || ''} ${s.provider || ''}`.trim(),
      s.number || '', (s.cli || s.app || '—'), s.message || '',
      s.currency || '$', s.payout != null ? s.payout : ''
    ]);
  const foot = `<td><b>Total SMS ${rows.length}</b></td><td></td><td></td><td></td>
    <td><b>Currency</b><br>${ZY_CCY.join('<br>')}</td>
    <td></td><td><b>My Payout</b><br>${zySumByCcy(data, s => s.payout)}</td>`;
  body.innerHTML = zyDT2('dt-cdr', {
    cols: ['Date', 'Range', 'Number', 'CLI', 'SMS', 'Currency', 'My Payout'],
    rows, sort: 0, dir: -1, footRow: foot });
  zy2Render('dt-cdr');
}

/* ═══ SMS TEST PANEL ════════════════════════════════════════ */
async function pgSmsTestPanel() {
  const c = document.getElementById('page-content');
  zyCrumb(['SMS Test Panel']);
  c.innerHTML = `<div class="zy-intro">Here you can see all test numbers.. you can make call on them and see test reports.</div>
    <div class="zy-panel">
      <div class="zy-panel-head">SMS Test Numbers
        <div class="zy-head-acts">
          ${zyS2('tp-range', 'Select Range', [])}
          <button class="zy-act zy-act-red zy-act-wide" onclick="zyTestFilter()">Filter</button>
        </div>
      </div>
      <div class="zy-panel-body"><div class="zy-loading">Loading…</div></div>
    </div>
    <div class="zy-panel"><div class="zy-panel-head">Recent SMS Test</div>
      <div class="zy-panel-body" id="tp-recent"><div class="zy-loading">Loading…</div></div></div>`;

  const [ranges, nums, logs] = await Promise.all([
    apiFetch('/api/numbers/sms-ranges'),
    apiFetch('/api/sms/test-numbers?limit=500'),
    apiFetch('/api/sms/test-logs?limit=500')
  ]);
  ZY_RANGES = zyList(ranges);
  ZY_S2['tp-range'].items = ZY_RANGES.map(r => r.name || r.country || '');

  ZY_TESTNUMS = zyList(nums).map(n => [n.range_label || '—', n.number || '']);

  c.querySelector('.zy-panel-body').innerHTML = zyDT2('dt-testnums', {
    cols: ['Range', 'Test Number'], rows: ZY_TESTNUMS });
  zy2Render('dt-testnums');

  const mask = s => String(s || '').replace(/./g, '*').slice(0, 6);
  const rows = zyList(logs).map(s => [
    zyDateOnly(s.timestamp), s.range_label || '—',
    s.number || '', zyMaskCli(s.cli), mask(s.message)
  ]);
  document.getElementById('tp-recent').innerHTML = zyDT2('dt-testlog', {
    cols: ['Date', 'Range', 'Number', 'CLI', 'SMS'], rows, sort: 0, dir: -1 });
  zy2Render('dt-testlog');
}
function zyTestFilter() {
  const q = zyS2Value('tp-range').toLowerCase();
  const t = ZYT2['dt-testnums']; if (!t) return;
  t.rows = q ? ZY_TESTNUMS.filter(r => String(zyCell2(r[0]).v).toLowerCase().includes(q)) : ZY_TESTNUMS;
  t.page = 1; zy2Render('dt-testnums');
}

/* ── router ─────────────────────────────────────────────────── */
(function zyHookClientPages() {
  const map = {
    'dashboard': () => pgDashboard(),
    'my-numbers': pgMyNumbers,
    'my-sms': pgMySms,
    'sms-test-panel': pgSmsTestPanel
  };
  const prev = loadPage;
  loadPage = function (page) {
    if (map[page]) {
      document.getElementById('zy-user-menu')?.classList.remove('open');
      if (window.innerWidth < 992) document.getElementById('zy-mega')?.classList.remove('open');
      document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));
      document.getElementById('nav-' + page)?.classList.add('active');
      window.scrollTo({ top: 0 });
      try { sessionStorage.setItem('client_current_page', page); } catch (e) {}
      map[page]();
      return;
    }
    prev(page);
  };
})();
