(() => {
  const el = id => document.getElementById(id);
  const materials = ['Paper', 'Metal', 'Plastic', 'General waste'];
  let station = {};
  let busy = false;
  let pollNumber = 0;
  let pollTimer;
  let staleTimer;
  let stopped = false;
  const dirty = new Set();
  function labeled(text, control) {
    const label = document.createElement('label');
    label.append(text, control);
    return label;
  }
  function select(values) {
    const node = document.createElement('select');
    for (const [value, name] of values) node.add(new Option(name, value));
    return node;
  }
  const mappings = [];
  for (const [kind, group, name] of [['servo','servos','Gate'], ['level','levels','Sensor']]) {
    for (let channel = 0; channel < 4; channel++) {
      const title = name + ' ' + (channel + 1);
      const node = select([['','Unassigned'], ...materials.map(k => [k,k])]);
      node.id = 'assign-' + kind + '-' + channel;
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = 'Save';
      button.setAttribute('aria-label', 'Save assignment for ' + title);
      const row = document.createElement('div');
      row.className = 'assignment';
      row.append(labeled(title, node), button);
      const readingNote = document.createElement('small');
      row.append(readingNote);
      let service = null;
      if (kind === 'servo') {
        // Take a faulty gate out of service without re-uploading. The controller saves the choice.
        service = document.createElement('button');
        service.type = 'button';
        service.className = 'service';
        service.addEventListener('click', () => {
          const inService = station.status?.settings?.servos?.[channel]?.enabled === false;
          void send('/api/hardware/action', {op:'set_service', channel, in_service:inService},
            title + (inService ? ' is back in service.' : ' is out of service and will not move.'));
        });
        row.append(service);
      }
      el(kind + '-assignments').append(row);
      node.addEventListener('change', () => {
        dirty.add(node);
        render();
      });
      button.addEventListener('click', () => send('/api/hardware/action', {
        op:'assign_' + kind, channel, material:node.value || null
      }, title + ' assignment saved.', node));
      mappings.push({node,button,group,channel,readingNote,service});
    }
  }
  const reading = (value,suffix) => Number.isFinite(value) ? Number(value.toFixed(1)) + suffix : 'unknown';
  function render() {
    const status = station.status;
    const cfg = status?.settings;
    const online = station.online === true && Number.isFinite(station.age_s) && station.age_s <= 10 && Boolean(cfg);
    const configuredInArduino = status?.configuration_source === 'arduino';
    const t = online ? status.telemetry : null;
    const connection = online ? 'Controller online' : station.paired ? 'Controller offline' :
      station.paired === false ? 'Controller unpaired' : station.error ? 'Service unavailable' : 'Checking controller…';
    if (el('controller-connection').textContent !== connection) el('controller-connection').textContent = connection;
    el('controller-connection').dataset.online = String(online);
    el('hardware-telemetry').textContent = online ? 'Last reading ' + Math.ceil(station.age_s) + ' s ago · Gate ' + (status.gate || 'unknown') :
      station.error || (station.paired ? 'Waiting for current telemetry.' : 'Pair the bin controller to see readings and assign its channels.');
    const decision = station.sort;
    const sortText = el('hardware-sort');
    sortText.hidden = !(station.paired && decision?.phase);
    if (!sortText.hidden) {
      const route = ['confirmed','blocked'].includes(decision.phase) && materials.includes(decision.material)
        ? decision.material + (materials.includes(decision.destination) ? ' → ' + decision.destination : decision.preview ? '' : ' · held') + ' · ' : '';
      sortText.textContent = (decision.preview ? 'Camera preview · ' : online ? 'Sorting · ' : 'Last reported sorting state · ') + route + (station.camera_error || decision.message || decision.phase);
    }
    const address = el('hardware-pair').elements.address;
    if (!address.value && station.address && document.activeElement !== address) address.value = station.address;
    const calibration = status?.angle_calibration;
    const testing = status?.gate_test_menu === true;
    const canAssign = online && configuredInArduino && !calibration && !testing && status.gate === 'idle';
    let assigned = 0;
    for (const {node,button,group,channel,readingNote,service} of mappings) {
      const entry = cfg?.[group]?.[channel];
      const material = entry?.material || '';
      if (materials.includes(material)) assigned++;
      if (!dirty.has(node)) node.value = material;
      if (node.value === material) dirty.delete(node);
      node.disabled = busy || !canAssign;
      button.disabled = node.disabled || node.value === material;
      if (group === 'levels') {
        readingNote.textContent = 'Distance ' + reading(t?.distance_cm?.[channel],' cm');
      } else {
        const showAngles = online && Number.isInteger(entry?.home_deg) && Number.isInteger(entry?.open_deg);
        const outOfService = online && entry?.enabled === false;
        const travel = Number.isInteger(entry?.min_deg) && Number.isInteger(entry?.max_deg)
          ? ' · Travel ' + entry.min_deg + '–' + entry.max_deg + '°' : '';
        readingNote.hidden = !showAngles && !outOfService;
        readingNote.dataset.outOfService = String(outOfService);
        readingNote.textContent = outOfService ? 'Out of service · This motor will not move' :
          showAngles ? (entry.angle_source === 'confirmed' ? 'Saved' : 'Sketch default') +
          ' · Home ' + entry.home_deg + '° · Open ' + entry.open_deg + '°' + travel : '';
        if (service) {
          service.hidden = !online || entry?.installed === false || typeof entry?.enabled !== 'boolean';
          service.textContent = entry?.enabled === false ? 'Return to service' : 'Take out of service';
          service.setAttribute('aria-label', service.textContent + ' · Gate ' + (channel + 1));
          service.disabled = busy || !canAssign;
        }
      }
    }
    let mode = 'Waiting for controller readings.';
    if (online) {
      if (!configuredInArduino) mode = 'Upload the current CampusBinDisplay sketch to edit assignments.';
      else if (calibration?.source === 'dashboard') mode = 'Motor ' + (calibration.channel + 1) +
        ' calibration is open in Gate calibration above. Sorting and assignments are paused.';
      else if (calibration?.step === 'select') mode = status.gate === 'idle'
        ? 'Choose a motor (1–4) in Arduino Serial Monitor to set its angles. Sorting and assignments are paused.'
        : 'The gate is moving. Choose a motor in Arduino Serial Monitor after the gate returns home.';
      else if (calibration) mode = 'Gate ' + (calibration.channel + 1) + ' · setting the ' +
        calibration.step + ' angle in Arduino Serial Monitor. Sorting and assignments are paused.';
      else if (testing) mode = 'Motor test in Arduino Serial Monitor. Send CANCEL there to exit the motor menu.';
      else if (assigned < mappings.length) mode = assigned + ' of 8 assigned · Sorting starts when all eight are assigned.';
      else if (status.actuator_driver_ready === false) mode = '8 of 8 assigned · Gate driver unavailable.';
      else mode = '8 of 8 assigned · ' + (status.mode === 'auto' ? 'Automatic sorting enabled.' : 'Sorting paused.');
      if (configuredInArduino && !calibration && !testing && status.gate !== 'idle') mode += ' Assignments unlock when the gate is idle.';
      (cfg?.servos || []).forEach((servo, i) => {
        if (servo?.enabled === false) mode += ' Gate ' + (i + 1) + ' is out of service' +
          (materials.includes(servo.material) ? ', so ' + servo.material + ' items are held.' : '.');
      });
    }
    el('hardware-mode').textContent = mode;
    renderCalibrator(online);
    el('hardware-gas-reading').textContent = 'Gas sensor ' + reading(t?.gas_raw,' ADC counts') + ' · ' + (t?.gas_state || 'Unknown');
    for (const node of el('hardware-pair').elements) node.disabled = busy;
  }
  function publish(snapshot) {
    clearTimeout(staleTimer);
    if (station.address && snapshot.address && station.address !== snapshot.address) {
      dirty.clear();
    }
    station = snapshot;
    render();
    window.dispatchEvent(new CustomEvent('campus-controller',{detail:station}));
    if (snapshot.online && Number.isFinite(snapshot.age_s) && snapshot.age_s <= 10) {
      staleTimer = setTimeout(() => {
        if (station === snapshot && !stopped) publish({...snapshot,online:false,age_s:10.01,error:'Controller readings are stale.'});
      },(10-snapshot.age_s)*1000+15);
    }
  }
  async function poll() {
    const number = ++pollNumber;
    const started = performance.now();
    clearTimeout(pollTimer);
    try {
      const r = await fetch('/api/hardware',{cache:'no-store',signal:AbortSignal.timeout(4000)});
      if (!r.ok) throw new Error();
      const data = await r.json();
      if (number === pollNumber && !stopped) publish(data);
    } catch {
      if (number === pollNumber && !stopped) publish({...station,online:false,age_s:null,vision_settings:null,sort:null,error:'Controller service unavailable.'});
    } finally {
      if (number === pollNumber && !stopped) pollTimer = setTimeout(poll,Math.max(0,5000-(performance.now()-started)));
    }
  }
  const requestId = () => Array.from(crypto.getRandomValues(new Uint8Array(12)), x => x.toString(16).padStart(2,'0')).join('');
  async function send(path, payload, message, savedNode = null, noteId = 'hardware-feedback') {
    if (busy) return false;
    busy = true;
    let accepted = false;
    const note = el(noteId);
    note.textContent = 'Sending to the controller…';
    render();
    try {
      const response = await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({...payload,request_id:requestId()}),signal:AbortSignal.timeout(10000)});
      const data = await response.json();
      if (!response.ok || data.ok === false) throw new Error(data.error || 'Controller rejected the change.');
      if (savedNode) dirty.delete(savedNode);
      note.textContent = message;
      accepted = true;
      if (path.endsWith('/pair')) el('hardware-pair').elements.token.value = '';
    } catch (e) {
      note.textContent = e instanceof TypeError || e.name === 'TimeoutError'
        ? 'No confirmation received. Check the controller before repeating the command.' : e.message;
    } finally {
      await poll();
      busy = false;
      render();
    }
    return accepted;
  }

  // Gate calibrator: live slider previews, closed/open points saved to the controller.
  const cal = {channel: null, closed: null, open: null};
  for (let channel = 0; channel < 4; channel++) el('cal-motor').add(new Option('Motor ' + (channel + 1), String(channel)));
  const calServo = channel => station.status?.settings?.servos?.[channel];
  const motorName = channel => 'Motor ' + (channel + 1) + (materials.includes(calServo(channel)?.material) ? ' · ' + calServo(channel).material : '');
  let previewTimer;
  let previewBusy = false;
  let previewWanted = null;
  function showAngle(value) {
    el('cal-angle').value = String(value);
    el('cal-readout').textContent = value + '°';
  }
  function showPoints() {
    el('cal-closed').textContent = 'Closed ' + (Number.isInteger(cal.closed) ? cal.closed + '°' : '—');
    el('cal-open').textContent = 'Open ' + (Number.isInteger(cal.open) ? cal.open + '°' : '—');
  }
  function openPanel(channel) {
    const servo = calServo(channel) || {};
    const low = Number.isInteger(servo.min_deg) ? servo.min_deg : 0;
    const high = Number.isInteger(servo.max_deg) ? servo.max_deg : 180;
    cal.channel = channel;
    cal.closed = Number.isInteger(servo.home_deg) ? servo.home_deg : null;
    cal.open = Number.isInteger(servo.open_deg) ? servo.open_deg : null;
    const slider = el('cal-angle');
    slider.min = String(low);
    slider.max = String(high);
    const preview = station.status?.angle_calibration?.preview_deg;
    showAngle(Number.isInteger(preview) ? preview : Number.isInteger(cal.closed) ? cal.closed : low);
    el('cal-range').textContent = motorName(channel) + ' · allowed travel ' + low + '–' + high +
      '° · closes after 2 minutes without a change';
    el('cal-motor').value = String(channel);
    showPoints();
  }
  async function flushPreview() {
    if (previewBusy || previewWanted === null) return;
    const degrees = previewWanted;
    previewWanted = null;
    previewBusy = true;
    try {
      const response = await fetch('/api/hardware/action', {method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({op:'calibrate_preview', degrees}), signal:AbortSignal.timeout(5000)});
      const data = await response.json().catch(() => ({}));
      el('cal-note').textContent = response.ok && data.ok !== false
        ? 'Motor ' + (cal.channel + 1) + ' gliding to ' + degrees + '°.' : data.error || 'The controller did not accept that angle.';
    } catch {
      el('cal-note').textContent = 'No reply from the controller. Check its Wi-Fi connection.';
    } finally {
      previewBusy = false;
      if (previewWanted !== null) void flushPreview();
    }
  }
  function queuePreview(degrees) {
    showAngle(degrees);
    previewWanted = degrees;
    clearTimeout(previewTimer);
    previewTimer = setTimeout(flushPreview, 120);
  }
  el('cal-angle').addEventListener('input', () => queuePreview(Number(el('cal-angle').value)));
  for (const [id, step] of [['cal-minus', -1], ['cal-plus', 1]]) {
    el(id).addEventListener('click', () => {
      const slider = el('cal-angle');
      const next = Math.min(Number(slider.max), Math.max(Number(slider.min), Number(slider.value) + step));
      queuePreview(next);
    });
  }
  // Marking a point re-sends the current angle, which also restarts the controller's 2-minute idle timer.
  for (const [id, point] of [['cal-set-closed', 'closed'], ['cal-set-open', 'open']]) {
    el(id).addEventListener('click', () => {
      cal[point] = Number(el('cal-angle').value);
      showPoints();
      queuePreview(cal[point]);
      render();
    });
  }
  el('cal-start').addEventListener('click', async () => {
    const channel = Number(el('cal-motor').value);
    if (await send('/api/hardware/action', {op:'calibrate_start', channel},
      motorName(channel) + ' is ready. Drag the slider to move it; sorting is paused.', null, 'cal-note')) openPanel(channel);
  });
  el('cal-save').addEventListener('click', () => {
    const channel = cal.channel;
    void send('/api/hardware/action', {op:'calibrate_save', home:cal.closed, open:cal.open},
      motorName(channel) + ' saved: closed ' + cal.closed + '°, open ' + cal.open + '°. It is gliding home; sorting resumes.', null, 'cal-note');
  });
  el('cal-cancel').addEventListener('click', () => {
    void send('/api/hardware/action', {op:'calibrate_cancel'}, 'Calibration cancelled. The saved angles are unchanged.', null, 'cal-note');
  });
  el('cal-test').addEventListener('click', () => {
    const channel = Number(el('cal-motor').value);
    void send('/api/hardware/action', {op:'test_gate', channel},
      motorName(channel) + ' opening for ' + Math.round((station.status?.gate_open_ms || 6000) / 1000) +
      ' seconds, then closing.', null, 'cal-note');
  });
  function renderCalibrator(online) {
    const status = station.status;
    const session = status?.angle_calibration;
    const mine = online && session?.source === 'dashboard' && Number.isInteger(session.channel);
    if (mine && cal.channel !== session.channel) openPanel(session.channel);
    if (!mine) cal.channel = null;
    el('cal-panel').hidden = !mine;
    for (let channel = 0; channel < 4; channel++) {
      const option = el('cal-motor').options[channel];
      const servo = calServo(channel);
      option.textContent = motorName(channel) + (servo?.enabled === false ? ' (out of service)' : '');
      option.disabled = servo?.enabled === false;
    }
    if (el('cal-motor').selectedOptions[0]?.disabled) {
      const usable = [...el('cal-motor').options].find(o => !o.disabled);
      if (usable) el('cal-motor').value = usable.value;
    }
    const idle = online && status?.gate === 'idle' && status?.configuration_source === 'arduino';
    el('cal-motor').disabled = busy || !online || Boolean(session);
    el('cal-start').disabled = busy || !idle || Boolean(session);
    el('cal-test').disabled = busy || !idle || Boolean(session) || status?.gate_test_menu === true;
    const valid = Number.isInteger(cal.closed) && Number.isInteger(cal.open) && Math.abs(cal.closed - cal.open) >= 3;
    el('cal-save').disabled = busy || !mine || !valid;
    for (const id of ['cal-angle','cal-minus','cal-plus','cal-set-closed','cal-set-open','cal-cancel']) el(id).disabled = busy || !mine;
    if (session?.source === 'serial') el('cal-note').textContent = 'Calibration is open in Arduino Serial Monitor. Finish it there or send CANCEL.';
  }
  el('hardware-pair').addEventListener('submit', event => {
    event.preventDefault();
    const {address,token} = el('hardware-pair').elements;
    void send('/api/hardware/pair',{address:address.value.trim(),token:token.value.trim()},'Controller paired.');
  });
  window.addEventListener('pagehide', () => { stopped=true; clearTimeout(pollTimer); clearTimeout(staleTimer); pollNumber++; });
  window.addEventListener('pageshow', event => { if (event.persisted) { stopped=false; void poll(); } });
  document.addEventListener('visibilitychange', () => { if (!document.hidden && !stopped) void poll(); });
  render();
  if (['http:','https:'].includes(location.protocol)) void poll();
})();
