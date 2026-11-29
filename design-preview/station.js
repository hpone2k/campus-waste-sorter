// Station control: live status, statistics, motor tests, calibration, service and assignments for B01.
(() => {
  const $ = id => document.getElementById(id);
  const MATERIALS = ['Paper', 'Plastic', 'Metal', 'General waste'];
  const PINS = [15, 16, 17, 18];
  const SESSION = 'station-' + Math.random().toString(36).slice(2, 10);
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const requestId = () => Array.from(crypto.getRandomValues(new Uint8Array(12)), x => x.toString(16).padStart(2, '0')).join('');
  let snap = null;
  let health = null;
  let busy = false;
  let camUrl = null;
  let camPaused = false;
  const prev = {};
  const cal = {channel: null, closed: null, open: null};
  const dirty = new Set();

  // ---------- small helpers ----------
  function el(tag, props = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (key === 'class') node.className = value;
      else if (key === 'dataset') Object.assign(node.dataset, value);
      else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
      else if (key in node) node[key] = value;
      else node.setAttribute(key, value);
    }
    node.append(...children);
    return node;
  }
  const clock = date => date.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', second: '2-digit'});
  let toastTimer;
  function toast(text) {
    $('toast').textContent = text;
    $('toast').classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => $('toast').classList.remove('show'), 3800);
  }
  function log(text, kind = 'info') {
    const item = el('li', {dataset: {kind}}, el('time', {textContent: clock(new Date())}), el('span', {textContent: text}));
    $('log').prepend(item);
    while ($('log').children.length > 200) $('log').lastChild.remove();
  }
  const status = () => snap?.status || null;
  const servos = () => status()?.settings?.servos || [];
  const levels = () => status()?.settings?.levels || [];
  const online = () => snap?.online === true && Boolean(status()?.settings);
  const motorFor = material => servos().findIndex(s => s?.material === material);
  const motorName = ch => 'Motor ' + (ch + 1) + (MATERIALS.includes(servos()[ch]?.material) ? ' · ' + servos()[ch].material : '');
  // Timings come from the controller (gate open time) and the vision service (decision window).
  const openSeconds = () => Math.round((status()?.gate_open_ms || 6000) / 1000);
  const decisionMs = () => health?.confirmation_ms || 3000;

  // ---------- controller actions ----------
  async function action(body, success, {receipt = true} = {}) {
    try {
      const response = await fetch('/api/hardware/action', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(receipt ? {...body, request_id: requestId()} : body), signal: AbortSignal.timeout(10000)});
      const data = await response.json().catch(() => ({}));
      if (!response.ok || data.ok === false) throw new Error(data.error || 'The controller rejected the request.');
      if (success) { log(success, 'ok'); toast(success); }
      return true;
    } catch (error) {
      const text = error.name === 'TimeoutError' || error instanceof TypeError
        ? 'No reply from the controller. Check it before retrying.' : error.message;
      log(text, 'error');
      toast(text);
      return false;
    }
  }
  async function exclusive(task) {
    if (busy) return;
    busy = true;
    render();
    try { await task(); } finally { busy = false; await poll(); }
  }
  async function waitForIdle(limitMs = 25000) {
    const end = performance.now() + limitMs;
    while (performance.now() < end) {
      await poll();
      if (status()?.gate === 'idle') return true;
      await sleep(600);
    }
    return false;
  }
  let testing = null;  // Channel of a test started from this page, shown as "Moving".
  async function testMotor(ch) {
    if (!await action({op: 'test_gate', channel: ch}, motorName(ch) + ': opening for ' + openSeconds() + ' seconds, then closing.')) return false;
    testing = ch;
    try {
      await sleep(1500);
      return await waitForIdle();
    } finally { testing = null; }
  }

  // ---------- motor cards ----------
  const motors = [];
  const polar = (deg, r = 88) => {
    const a = deg * Math.PI / 180;
    return [120 - r * Math.cos(a), 112 - r * Math.sin(a)];
  };
  const arc = (from, to, r = 88) => {
    const [x1, y1] = polar(from, r);
    const [x2, y2] = polar(to, r);
    return `M${x1.toFixed(1)} ${y1.toFixed(1)} A${r} ${r} 0 0 1 ${x2.toFixed(1)} ${y2.toFixed(1)}`;
  };
  function svg(tag, attrs) {
    const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    return node;
  }
  function buildMotor(ch) {
    const dial = svg('svg', {viewBox: '0 0 240 130', class: 'st-dial', role: 'img'});
    const parts = {
      arc: svg('path', {class: 'arc', d: arc(0, 180)}),
      travel: svg('path', {class: 'travel', d: arc(0, 180)}),
      closed: svg('line', {class: 'closed', x1: 120, y1: 112, x2: 120, y2: 112}),
      open: svg('line', {class: 'open', x1: 120, y1: 112, x2: 120, y2: 112}),
      needle: svg('line', {class: 'needle', x1: 120, y1: 112, x2: 120, y2: 112, visibility: 'hidden'}),
    };
    const t0 = svg('text', {x: 14, y: 128}); t0.textContent = '0°';
    const t180 = svg('text', {x: 206, y: 128}); t180.textContent = '180°';
    dial.append(parts.arc, parts.travel, parts.closed, parts.open, parts.needle, t0, t180);

    const select = el('select', {'aria-label': 'Material for Motor ' + (ch + 1),
      onchange: () => { dirty.add(select); render(); }});
    select.add(new Option('Unassigned', ''));
    for (const m of MATERIALS) select.add(new Option(m, m));
    const save = el('button', {type: 'button', textContent: 'Save', onclick: () => exclusive(async () => {
      if (await action({op: 'assign_servo', channel: ch, material: select.value || null},
        'Motor ' + (ch + 1) + ' now handles ' + (select.value || 'nothing') + '.')) dirty.delete(select);
    })});
    const test = el('button', {type: 'button', textContent: 'Test open & close', onclick: () => exclusive(() => testMotor(ch))});
    const calibrate = el('button', {type: 'button', textContent: 'Calibrate', onclick: () => exclusive(async () => {
      if (await action({op: 'calibrate_start', channel: ch}, motorName(ch) + ': calibration open. Sorting is paused.', {receipt: false})) openCal(ch);
    })});
    const service = el('button', {type: 'button', onclick: () => exclusive(async () => {
      const back = servos()[ch]?.enabled === false;
      await action({op: 'set_service', channel: ch, in_service: back},
        'Motor ' + (ch + 1) + (back ? ' is back in service.' : ' is out of service and will not move.'));
    })});

    // Inline calibrator
    const slider = el('input', {type: 'range', min: 0, max: 180, step: 1, 'aria-label': 'Motor ' + (ch + 1) + ' angle',
      oninput: () => queuePreview(Number(slider.value))});
    const readout = el('output', {textContent: '—'});
    const nudge = step => () => queuePreview(Math.min(Number(slider.max), Math.max(Number(slider.min), Number(slider.value) + step)));
    const minus = el('button', {type: 'button', textContent: '−1°', 'aria-label': 'One degree less', onclick: nudge(-1)});
    const plus = el('button', {type: 'button', textContent: '+1°', 'aria-label': 'One degree more', onclick: nudge(1)});
    const mark = point => () => { cal[point] = Number(slider.value); queuePreview(cal[point]); render(); };
    const setClosed = el('button', {type: 'button', onclick: mark('closed')});
    const setOpen = el('button', {type: 'button', onclick: mark('open')});
    const calSave = el('button', {type: 'button', textContent: 'Save to controller', onclick: () => exclusive(() =>
      action({op: 'calibrate_save', home: cal.closed, open: cal.open},
        motorName(ch) + ' saved: closed ' + cal.closed + '°, open ' + cal.open + '°.'))});
    const calCancel = el('button', {type: 'button', class: 'st-quiet', textContent: 'Cancel', onclick: () => exclusive(() =>
      action({op: 'calibrate_cancel'}, 'Calibration cancelled. Saved angles are unchanged.', {receipt: false}))});
    const calPanel = el('div', {class: 'st-cal', hidden: true},
      el('div', {class: 'st-cal-dial'}, minus, slider, plus), readout,
      el('div', {class: 'st-cal-points'}, setClosed, setOpen),
      el('div', {class: 'st-cal-save'}, calSave, calCancel),
      el('small', {class: 'st-muted', textContent: 'Closes on its own after 2 minutes without a change.'}));

    const badge = el('span', {class: 'st-badge'});
    const points = el('div', {class: 'st-points'});
    const card = el('article', {class: 'st-motor'},
      el('header', {}, el('h3', {textContent: 'Motor ' + (ch + 1)}), el('small', {textContent: 'GPIO ' + PINS[ch]})),
      badge, dial, points,
      el('div', {class: 'st-assign'}, select, save),
      el('div', {class: 'st-motor-actions'}, test, calibrate, service),
      calPanel);
    $('motor-grid').append(card);
    motors.push({ch, card, badge, dial, parts, points, select, save, test, calibrate, service,
      calPanel, slider, readout, minus, plus, setClosed, setOpen, calSave, calCancel});
  }
  function openCal(ch) {
    const s = servos()[ch] || {};
    cal.channel = ch;
    cal.closed = Number.isInteger(s.home_deg) ? s.home_deg : null;
    cal.open = Number.isInteger(s.open_deg) ? s.open_deg : null;
    const m = motors[ch];
    m.slider.min = String(Number.isInteger(s.min_deg) ? s.min_deg : 0);
    m.slider.max = String(Number.isInteger(s.max_deg) ? s.max_deg : 180);
    const live = status()?.angle_calibration?.preview_deg;
    showAngle(m, Number.isInteger(live) ? live : cal.closed ?? Number(m.slider.min));
  }
  function showAngle(m, value) {
    m.slider.value = String(value);
    m.readout.textContent = value + '°';
  }
  let previewTimer;
  let previewBusy = false;
  let previewWanted = null;
  function queuePreview(degrees) {
    if (cal.channel === null) return;
    showAngle(motors[cal.channel], degrees);
    previewWanted = degrees;
    clearTimeout(previewTimer);
    previewTimer = setTimeout(flushPreview, 120);
  }
  async function flushPreview() {
    if (previewBusy || previewWanted === null) return;
    const degrees = previewWanted;
    previewWanted = null;
    previewBusy = true;
    try {
      const response = await fetch('/api/hardware/action', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({op: 'calibrate_preview', degrees}), signal: AbortSignal.timeout(5000)});
      const data = await response.json().catch(() => ({}));
      if (!response.ok || data.ok === false) toast(data.error || 'The controller did not accept that angle.');
    } catch {
      toast('No reply from the controller.');
    } finally {
      previewBusy = false;
      if (previewWanted !== null) void flushPreview();
    }
  }
  function drawLine(line, deg, r = 82) {
    if (!Number.isInteger(deg)) { line.setAttribute('visibility', 'hidden'); return; }
    const [x, y] = polar(deg, r);
    line.setAttribute('x2', x.toFixed(1));
    line.setAttribute('y2', y.toFixed(1));
    line.setAttribute('visibility', 'visible');
  }
  function renderMotors() {
    const st = status();
    const ok = online() && st?.configuration_source === 'arduino';
    const idle = st?.gate === 'idle';
    const session = st?.angle_calibration;
    const mine = session?.source === 'dashboard' && Number.isInteger(session.channel) ? session.channel : null;
    if (mine === null) cal.channel = null;
    else if (cal.channel !== mine) openCal(mine);
    for (const m of motors) {
      const s = servos()[m.ch] || {};
      const out = s.enabled === false;
      const moving = st?.gate !== 'idle' && (testing === m.ch || (st?.active_material && st.active_material === s.material));
      const calibrating = mine === m.ch;
      const state = !ok ? 'offline' : out ? 'out' : calibrating ? 'calibrating' : moving ? 'moving' : 'ready';
      m.card.dataset.state = state;
      m.badge.dataset.state = state;
      m.badge.textContent = {offline: 'No controller', out: 'Out of service', calibrating: 'Calibrating', moving: 'Moving', ready: 'In service'}[state];
      const low = Number.isInteger(s.min_deg) ? s.min_deg : 0;
      const high = Number.isInteger(s.max_deg) ? s.max_deg : 180;
      m.parts.travel.setAttribute('d', arc(low, Math.max(low + 1, high)));
      drawLine(m.parts.closed, s.home_deg);
      drawLine(m.parts.open, s.open_deg);
      drawLine(m.parts.needle, calibrating ? Number(m.slider.value) : null, 92);
      m.dial.setAttribute('aria-label', 'Motor ' + (m.ch + 1) + ': closed ' + (s.home_deg ?? '—') + ' degrees, open ' + (s.open_deg ?? '—') + ' degrees');
      m.points.replaceChildren(
        el('span', {}, 'Closed ', el('b', {textContent: Number.isInteger(s.home_deg) ? s.home_deg + '°' : '—'})),
        el('span', {}, 'Open ', el('b', {textContent: Number.isInteger(s.open_deg) ? s.open_deg + '°' : '—'})),
        el('span', {}, 'Travel ', el('b', {textContent: low + '–' + high + '°'})));
      const material = s.material || '';
      if (!dirty.has(m.select)) m.select.value = material;
      if (m.select.value === material) dirty.delete(m.select);
      const free = ok && idle && !session && !busy && st?.gate_test_menu !== true;
      m.select.disabled = !free;
      m.save.disabled = !free || m.select.value === material;
      m.test.disabled = !free || out;
      m.calibrate.disabled = !free || out;
      m.service.disabled = !free || s.installed === false;
      m.service.textContent = out ? 'Return to service' : 'Take out of service';
      m.service.className = out ? '' : 'st-warn';
      m.calPanel.hidden = !calibrating;
      if (calibrating) {
        m.setClosed.textContent = 'Set as closed · ' + (Number.isInteger(cal.closed) ? cal.closed + '°' : '—');
        m.setOpen.textContent = 'Set as open · ' + (Number.isInteger(cal.open) ? cal.open + '°' : '—');
        const valid = Number.isInteger(cal.closed) && Number.isInteger(cal.open) && Math.abs(cal.closed - cal.open) >= 3;
        m.calSave.disabled = busy || !valid;
        for (const b of [m.slider, m.minus, m.plus, m.setClosed, m.setOpen, m.calCancel]) b.disabled = busy;
      }
    }
    const anyFree = ok && idle && !session && !busy;
    $('test-all').disabled = !anyFree || !servos().some(s => s?.enabled !== false);
  }

  // ---------- routing and sensors ----------
  const routeButtons = MATERIALS.map(material => {
    const button = el('button', {type: 'button', onclick: () => exclusive(() => testMotor(motorFor(material)))});
    $('route-buttons').append(button);
    return {material, button};
  });
  const sensors = [0, 1, 2, 3].map(ch => {
    const select = el('select', {'aria-label': 'Material for sensor ' + (ch + 1), onchange: () => { dirty.add(select); render(); }});
    select.add(new Option('Unassigned', ''));
    for (const m of MATERIALS) select.add(new Option(m, m));
    const save = el('button', {type: 'button', textContent: 'Save', onclick: () => exclusive(async () => {
      if (await action({op: 'assign_level', channel: ch, material: select.value || null},
        'Sensor ' + (ch + 1) + ' now measures ' + (select.value || 'nothing') + '.')) dirty.delete(select);
    })});
    const reading = el('p', {textContent: '—'});
    $('sensor-grid').append(el('article', {class: 'st-sensor'}, el('h3', {textContent: 'Sensor ' + (ch + 1)}),
      el('div', {class: 'st-assign'}, select, save), reading));
    return {ch, select, save, reading};
  });
  function renderRoutingAndSensors() {
    const st = status();
    const ok = online() && st?.configuration_source === 'arduino';
    const free = ok && st?.gate === 'idle' && !st?.angle_calibration && !busy && st?.gate_test_menu !== true;
    for (const {material, button} of routeButtons) {
      const ch = motorFor(material);
      const out = ch >= 0 && servos()[ch]?.enabled === false;
      button.replaceChildren(material + (ch >= 0 ? ' → Motor ' + (ch + 1) : ''),
        el('small', {textContent: ch < 0 ? 'No gate assigned' : out ? 'Gate out of service' : 'Opens ' + openSeconds() + ' s, then closes'}));
      button.disabled = !free || ch < 0 || out;
    }
    const t = st?.telemetry;
    for (const s of sensors) {
      const entry = levels()[s.ch] || {};
      const material = entry.material || '';
      if (!dirty.has(s.select)) s.select.value = material;
      if (s.select.value === material) dirty.delete(s.select);
      s.select.disabled = !free;
      s.save.disabled = !free || s.select.value === material;
      const cm = t?.distance_cm?.[s.ch];
      const space = material ? t?.available?.[material] : null;
      s.reading.textContent = (Number.isFinite(cm) ? cm.toFixed(1) + ' cm' : 'No echo') +
        (Number.isFinite(space) ? ' · ' + space + '% free' : '');
    }
  }

  // ---------- overview ----------
  function bars(container, rows) {
    container.replaceChildren(...rows.map(row => el('div', {class: 'st-bar', role: 'listitem', title: row.title},
      el('span', {textContent: row.label}),
      el('div', {class: 'st-bar-track'}, el('div', {class: 'st-bar-fill', dataset: {state: row.state || ''}, style: 'width:' + row.width + '%'})),
      el('span', {class: 'st-bar-value'}, row.value, row.note ? el('small', {textContent: ' ' + row.note}) : ''))));
  }
  function renderOverview() {
    const stats = snap?.stats;
    const st = status();
    $('kpi-sorted').textContent = stats ? String(stats.sorted) : '—';
    $('kpi-held').textContent = stats ? String(stats.held) : '—';
    $('kpi-fps').textContent = Number.isFinite(snap?.camera_fps) ? snap.camera_fps.toFixed(1) + ' fps' : '—';
    $('kpi-infer').textContent = Number.isFinite(snap?.inference_ms) ? snap.inference_ms + ' ms' : '—';
    $('kpi-gate').textContent = online() ? (st.gate === 'idle' ? 'Closed' : st.gate === 'open' ? 'Open' : 'Closing') : '—';
    if (stats?.since) $('stats-since').textContent = 'Counting since ' + new Date(stats.since * 1000).toLocaleString([], {dateStyle: 'medium', timeStyle: 'short'});
    const counts = stats?.counts || {};
    const top = Math.max(1, ...MATERIALS.map(m => counts[m]?.sorted || 0));
    bars($('chart-sorted'), MATERIALS.map(m => {
      const c = counts[m] || {sorted: 0, held: 0};
      return {label: m, width: 100 * c.sorted / top, value: String(c.sorted), note: c.held ? '· ' + c.held + ' held' : '',
        title: m + ': ' + c.sorted + ' sorted, ' + c.held + ' held'};
    }));
    const fullPct = st?.settings?.full_pct ?? 95;
    bars($('chart-fill'), MATERIALS.map(m => {
      const space = online() ? st.telemetry?.available?.[m] : null;
      const known = Number.isFinite(space);
      const full = known && 100 - space >= fullPct;
      return {label: m, width: known ? space : 0, state: full ? 'full' : '', value: known ? space + '%' : '—',
        note: full ? 'Full' : known ? 'free' : 'no reading', title: m + ': ' + (known ? space + '% space left' : 'no reading')};
    }));
    const t = online() ? st.telemetry : null;
    $('env-temp').textContent = Number.isFinite(t?.temperature_c) ? t.temperature_c.toFixed(1) + ' °C' : '—';
    $('env-rh').textContent = Number.isFinite(t?.humidity_pct) ? Math.round(t.humidity_pct) + ' %' : '—';
    $('env-gas').textContent = t ? (Number.isFinite(t.gas_raw) ? t.gas_raw + ' · ' : '') + (t.gas_state || 'Unknown') : '—';
    const events = stats?.events || [];
    const recent = $('recent');
    recent.replaceChildren(...(events.length ? events.slice(0, 12).map(e => el('li', {dataset: {outcome: e.outcome}},
      el('time', {textContent: clock(new Date(e.time * 1000))}),
      el('span', {textContent: e.outcome === 'sorted'
        ? e.material + ' → ' + (e.destination || e.material) + (e.motor ? ' · Motor ' + e.motor : '')
        : e.material + ' held · ' + e.message}))) : [el('li', {}, el('time', {textContent: ''}), el('span', {textContent: 'No sorting decisions yet.'}))]));
  }
  function renderPills() {
    const set = (id, state, text) => { $(id).dataset.state = state; $(id).textContent = text; };
    set('pill-server', health ? 'good' : 'bad', health ? 'Vision · ' + (String(health.device).startsWith('cuda') ? 'GPU' : 'CPU') : 'Vision offline');
    const st = status();
    set('pill-controller', online() ? 'good' : snap?.paired ? 'bad' : 'warn',
      online() ? 'Controller ' + (snap.address || '').replace('http://', '') : snap?.paired ? 'Controller offline' : 'Controller unpaired');
    const camError = snap?.camera_error;
    set('pill-camera', camError ? 'bad' : Number.isFinite(snap?.camera_fps) ? 'good' : 'warn',
      camError ? 'Camera unavailable' : Number.isFinite(snap?.camera_fps) ? 'Camera ' + snap.camera_fps.toFixed(1) + ' fps' : 'Camera waiting');
    const mode = !online() ? ['warn', 'Mode unknown'] : st.angle_calibration ? ['warn', 'Calibrating · sorting paused']
      : st.gate_test_menu ? ['warn', 'Motor test'] : st.mode === 'auto' ? ['good', 'Sorting on'] : ['warn', 'Sorting paused'];
    set('pill-mode', mode[0], mode[1]);
  }
  function render() {
    renderPills();
    renderOverview();
    renderMotors();
    renderRoutingAndSensors();
  }
  function transitions() {
    const st = status();
    const now = {
      online: online(),
      gate: st?.gate,
      cal: st?.angle_calibration ? 'Motor ' + (Number.isInteger(st.angle_calibration.channel) ? st.angle_calibration.channel + 1 : '?') +
        (st.angle_calibration.source === 'serial' ? ' (Serial Monitor)' : '') : null,
      sort: snap?.sort ? snap.sort.phase + ':' + (snap.sort.material || '') + ':' + snap.sort.message : null,
      out: servos().map(s => s?.enabled === false).join(),
    };
    if (prev.online !== undefined) {
      if (now.online !== prev.online) log(now.online ? 'Controller online.' : 'Controller offline.', now.online ? 'ok' : 'error');
      if (now.gate !== prev.gate && now.gate) log('Gate ' + now.gate + (st.active_material ? ' · ' + st.active_material : '') + '.');
      if (now.cal !== prev.cal) log(now.cal ? 'Calibration opened for ' + now.cal + '. Sorting paused.' : 'Calibration closed. Sorting resumes.');
      if (now.sort !== prev.sort && snap?.sort && ['confirmed', 'blocked'].includes(snap.sort.phase) && snap.sort.material) {
        log('Camera: ' + snap.sort.material + ' · ' + snap.sort.message, snap.sort.phase === 'blocked' ? 'error' : 'ok');
      }
    }
    Object.assign(prev, now);
  }

  // ---------- polling ----------
  async function poll() {
    try {
      const response = await fetch('/api/hardware', {cache: 'no-store', signal: AbortSignal.timeout(4000)});
      if (!response.ok) throw new Error();
      snap = await response.json();
    } catch {
      snap = snap ? {...snap, online: false} : null;
      health = null;
    }
    render();
    transitions();
  }
  async function pollLoop() {
    for (;;) {
      if (!busy) await poll();
      await sleep(document.hidden ? 4000 : 1000);
    }
  }
  async function healthLoop() {
    for (;;) {
      try { health = await (await fetch('/api/health', {cache: 'no-store', signal: AbortSignal.timeout(4000)})).json(); }
      catch { health = null; }
      renderPills();
      await sleep(15000);
    }
  }

  // ---------- live camera ----------
  function showCamError(text) {
    $('cam-empty').textContent = text;
    $('cam-empty').hidden = false;
    $('cam-box').hidden = true;
  }
  function showFrame(data) {
    $('cam-img').src = data.image;
    $('cam-empty').hidden = true;
    const item = (data.detections || [])[0];
    const box = $('cam-box');
    if (item?.box) {
      const [x1, y1, x2, y2] = item.box;
      Object.assign(box.style, {left: x1 * 100 + '%', top: y1 * 100 + '%', width: (x2 - x1) * 100 + '%', height: (y2 - y1) * 100 + '%'});
      $('cam-box-label').textContent = item.category + ' · ' + Math.round((item.confidence || 0) * 100) + '%';
      box.hidden = false;
    } else box.hidden = true;
    const s = data.sorting || {};
    const phase = {ready: 'Ready for an item', checking: 'Checking…', confirmed: 'Confirmed', blocked: 'Held',
      multiple: 'More than one item', calibrating: 'Learning the background'}[s.phase] || s.phase || '—';
    $('cam-decision').textContent = phase + (s.material ? ' · ' + s.material + (s.destination && s.destination !== s.material ? ' → ' + s.destination : '') : '');
    $('cam-progress').style.width = s.phase === 'checking' ? Math.min(100, 100 * (decisionMs() - (s.remaining_ms || 0)) / decisionMs()) + '%'
      : s.phase === 'confirmed' ? '100%' : '0%';
    $('cam-detail').textContent = (s.message || '') + (s.preview ? ' (camera preview only, sorting paused)' : '') +
      ' · Scene: ' + (data.live_scene || 'unknown') + ' · ' + data.elapsed_ms + ' ms';
  }
  async function camLoop() {
    for (;;) {
      if (camPaused || document.hidden) { await sleep(500); continue; }
      if (!camUrl) {
        try { camUrl = (await (await fetch('/api/wifi-camera', {cache: 'no-store'})).json()).url; } catch { camUrl = null; }
        if (!camUrl) { showCamError('No camera is paired with the laptop.'); await sleep(3000); continue; }
      }
      try {
        const response = await fetch('/api/camera', {method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({url: camUrl, scene_session: SESSION}), signal: AbortSignal.timeout(9000)});
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.error || 'Camera unavailable.');
        showFrame(data);
      } catch (error) {
        showCamError(error.message || 'Camera unavailable.');
        if (/paired/i.test(error.message || '')) camUrl = null;
        await sleep(1500);
      }
    }
  }

  // ---------- wiring ----------
  for (let ch = 0; ch < 4; ch++) buildMotor(ch);
  $('test-all').addEventListener('click', () => exclusive(async () => {
    const list = servos().map((s, ch) => ({s, ch})).filter(({s}) => s?.enabled !== false);
    log('Testing ' + list.length + ' motors one after another.');
    for (const {ch} of list) {
      if (!await waitForIdle()) { log('A gate did not close in time; test stopped.', 'error'); return; }
      if (!await testMotor(ch)) return;
    }
    log('All in-service motors tested.', 'ok');
    toast('All in-service motors tested.');
  }));
  $('reset-stats').addEventListener('click', () => exclusive(async () => {
    if (!confirm('Reset the sorting counts here and on the bin display? Gate angles and assignments are not affected.')) return;
    const r = await fetch('/api/hardware/reset-stats', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'});
    const data = await r.json().catch(() => ({}));
    log(!r.ok ? 'Could not reset the counts.' : data.controller_error || 'Sorting counts reset here and on the bin display.',
      r.ok && !data.controller_error ? 'ok' : 'error');
  }));
  $('reset-bg').addEventListener('click', async () => {
    const r = await fetch('/api/hardware/reset-background', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'});
    log(r.ok ? 'Camera background reset. Keep the sorting area clear for a moment.' : 'Could not reset the background.', r.ok ? 'ok' : 'error');
    toast(r.ok ? 'Background reset. Keep the area clear.' : 'Could not reset the background.');
  });
  $('cam-toggle').addEventListener('click', () => {
    camPaused = !camPaused;
    $('cam-toggle').textContent = camPaused ? 'Resume view' : 'Pause view';
  });
  $('log-clear').addEventListener('click', () => $('log').replaceChildren());
  render();
  log('Station control opened.');
  void pollLoop();
  void healthLoop();
  void camLoop();
})();
