(() => {
  const el = id => document.getElementById(id);
  const materials = ['Paper', 'Metal', 'Plastic', 'General waste'];
  const rangeFields = [
    ['full_pct', 'Full compartment threshold (%)', 1, 100, 1],
    ['gas_delta', 'Gas rise above baseline (ADC counts)', 1, 4095, 1],
    ['temp_offset', 'Temperature correction (°C)', -20, 20, 0.1],
    ['rh_offset', 'Humidity correction (% RH)', -30, 30, 0.1],
    ['temp_high', 'High temperature (°C)', -40, 80, 0.1],
    ['rh_high', 'High humidity (% RH)', 0, 100, 0.1]
  ];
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
  for (const [kind, group, name] of [['servo','servos','Gate'], ['level','levels','US']]) {
    for (let channel = 0; channel < 4; channel++) {
      const node = select([['','Unassigned'], ...materials.map(k => [k,k])]);
      node.id = 'assign-' + kind + '-' + channel;
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = 'Save';
      const title = name + ' ' + (channel + 1);
      button.setAttribute('aria-label', 'Save assignment for ' + title);
      const row = document.createElement('div');
      row.className = 'assignment';
      row.append(labeled(title, node), button);
      el('hardware-assignments').append(row);
      node.addEventListener('change', () => dirty.add(node));
      button.addEventListener('click', () => action({op:'assign_' + kind, channel, material:node.value || null},
        title + ' assignment saved.', [node]));
      mappings.push({node,button,group,channel,name});
    }
  }
  const environment = new Map();
  const dht = select([['DHT11','DHT11'],['DHT22','DHT22']]);
  dht.id = 'hardware-dht_type';
  environment.set('dht_type', dht);
  el('environment-fields').append(labeled('Humidity / temperature sensor', dht));
  for (const [key,text,min,max,step] of rangeFields) {
    const node = document.createElement('input');
    Object.assign(node, {id:'hardware-' + key,type:'number',min,max,step,required:true});
    environment.set(key, node);
    el(key === 'full_pct' ? 'fullness-field' : 'environment-fields').append(labeled(text,node));
  }
  for (const node of environment.values()) node.addEventListener('input', () => dirty.add(node));
  const pulse = el('hardware-pulse');
  Object.assign(pulse,{min:500,max:2500,value:1500});
  const gatePulses = new Map();
  pulse.addEventListener('input', () => gatePulses.set(Number(el('hardware-gate').value),pulse.value));
  for (const id of ['hardware-gate','hardware-ultrasonic']) {
    for (let i=0;i<4;i++) el(id).add(new Option('',String(i)));
    el(id).addEventListener('change', render);
  }
  const reading = (value,suffix) => Number.isFinite(value) ? Number(value.toFixed(1)) + suffix : 'unknown';
  function render() {
    const status = station.status;
    const cfg = status?.settings;
    const online = station.online === true && Number.isFinite(station.age_s) && station.age_s <= 10 && Boolean(cfg);
    const calibration = online && status.mode === 'calibration';
    const t = online ? status.telemetry : null;
    const connection = online ? 'Controller online' : station.paired ? 'Controller offline' :
      station.paired === false ? 'Controller unpaired' : station.error ? 'Service unavailable' : 'Checking controller…';
    if (el('controller-connection').textContent !== connection) el('controller-connection').textContent = connection;
    el('controller-connection').dataset.online = String(online);
    el('hardware-telemetry').textContent = online ? 'Last reading ' + Math.ceil(station.age_s) + ' s ago · Gate ' + (status.gate || 'unknown') :
      station.error || (station.paired ? 'Waiting for current telemetry.' : 'Pair the bin controller to read sensors and calibrate the gates.');
    const decision = station.sort;
    const sortText = el('hardware-sort');
    sortText.hidden = !(station.paired && decision?.phase);
    if (!sortText.hidden) {
      const route = ['confirmed','blocked'].includes(decision.phase) && materials.includes(decision.material)
        ? decision.material + (materials.includes(decision.destination) ? ' → ' + decision.destination : ' · held') + ' · ' : '';
      sortText.textContent = (online ? 'Autonomous sorting · ' : 'Last reported sorting state · ') + route + (station.camera_error || decision.message || decision.phase);
    }
    el('hardware-mode').textContent = online ? calibration ? 'Calibration mode · automatic sorting paused' : 'Automatic sorting mode' : 'Controller mode unknown';
    const modeButton = el('hardware-toggle-mode');
    modeButton.textContent = calibration ? 'Resume automatic sorting' : 'Enter calibration';
    modeButton.disabled = busy || !online;
    const address = el('hardware-pair').elements.address;
    if (!address.value && station.address && document.activeElement !== address) address.value = station.address;
    for (const {node,button,group,channel,name} of mappings) {
      const material = cfg?.[group]?.[channel]?.material || '';
      if (!dirty.has(node)) node.value = material;
      node.disabled = button.disabled = busy || !calibration;
      const selector = group === 'servos' ? el('hardware-gate') : el('hardware-ultrasonic');
      selector.options[channel].text = name + ' ' + (channel+1) + ' · ' + (material || 'Unassigned');
    }
    const g = Number(el('hardware-gate').value), u = Number(el('hardware-ultrasonic').value);
    const gate = cfg?.servos?.[g], sensor = cfg?.levels?.[u];
    if (document.activeElement !== pulse) pulse.value = gatePulses.get(g) ?? gate?.home_us ?? 1500;
    el('gate-positions').textContent = 'Saved home ' + reading(gate?.home_us,' µs') + ' · Drop ' + reading(gate?.open_us,' µs');
    el('sensor-distances').textContent = 'Current ' + reading(t?.distance_cm?.[u],' cm') + ' · Empty ' + reading(sensor?.empty_cm,' cm') + ' · Full ' + reading(sensor?.full_cm,' cm');
    const alertAt = Number.isFinite(cfg?.gas_baseline) && Number.isFinite(cfg?.gas_delta) ? cfg.gas_baseline + cfg.gas_delta : null;
    el('hardware-gas-reading').textContent = 'Gas sensor ' + reading(t?.gas_raw,' counts') + ' · Baseline ' + reading(cfg?.gas_baseline,' counts') +
      ' · Alert at ' + reading(alertAt,' counts') + ' · ' + (t?.gas_state || 'Unknown');
    for (const [k,node] of environment) {
      if (!dirty.has(node)) node.value = cfg?.[k] ?? '';
      node.disabled = busy || !calibration;
    }
    pulse.disabled = busy || !calibration;
    for (const b of document.querySelectorAll('#hardware [data-action],#hardware-environment button:not([type]),#hardware-fullness button')) {
      b.disabled = busy || !calibration;
    }
    for (const node of el('hardware-pair').elements) node.disabled = busy;
  }
  function publish(snapshot) {
    clearTimeout(staleTimer);
    if (station.address && snapshot.address && station.address !== snapshot.address) {
      dirty.clear();
      gatePulses.clear();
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
  async function send(path, payload, message, saved = []) {
    if (busy) return;
    busy = true;
    const note = el('hardware-feedback');
    note.textContent = 'Sending to the controller…';
    render();
    try {
      const response = await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({...payload,request_id:requestId()}),signal:AbortSignal.timeout(10000)});
      const data = await response.json();
      if (!response.ok || data.ok === false) throw new Error(data.error || 'Controller rejected the change.');
      for (const node of saved) dirty.delete(node);
      note.textContent = message;
      if (path.endsWith('/pair')) el('hardware-pair').elements.token.value = '';
    } catch (e) {
      note.textContent = e instanceof TypeError || e.name === 'TimeoutError'
        ? 'No confirmation received. Check the controller before repeating the command.' : e.message;
    } finally {
      await poll();
      busy = false;
      render();
    }
  }
  function action(payload,message,saved) { return send('/api/hardware/action',payload,message,saved); }
  el('hardware-toggle-mode').addEventListener('click', () => {
    const value = station.status?.mode === 'calibration' ? 'auto' : 'calibration';
    void action({op:'mode',value}, value === 'auto' ? 'Automatic sorting resumed.' : 'Calibration mode selected.');
  });
  const opNames = {preview:'preview',home:'save_home',drop:'save_open',test:'test',empty:'capture_empty',full:'capture_full',baseline:'gas_baseline'};
  const reports = {preview:'Pulse preview accepted.',home:'Home position saved.',drop:'Drop position saved.',test:'Gate test accepted.',
    empty:'Empty distance captured.',full:'Full distance captured.',baseline:'Gas baseline captured.'};
  for (const b of document.querySelectorAll('#hardware [data-action]')) b.addEventListener('click', () => {
    const key = b.dataset.action;
    const payload = {op:opNames[key]};
    if (key !== 'baseline') payload.channel = Number(el(['empty','full'].includes(key) ? 'hardware-ultrasonic' : 'hardware-gate').value);
    if (['preview','home','drop'].includes(key)) {
      if (!pulse.reportValidity()) return;
      payload.value = pulse.valueAsNumber;
    }
    void action(payload,reports[key]);
  });
  el('hardware-fullness').addEventListener('submit', event => {
    event.preventDefault();
    const node = environment.get('full_pct');
    void action({op:'settings',full_pct:node.valueAsNumber},'Full compartment threshold saved.',[node]);
  });
  el('hardware-environment').addEventListener('submit', event => {
    event.preventDefault();
    const changes = {};
    const saved = [];
    for (const [k,node] of environment) if (k !== 'full_pct' && dirty.has(node)) {
      changes[k] = node.type === 'number' ? node.valueAsNumber : node.value;
      saved.push(node);
    }
    if (saved.length) void action({op:'settings',...changes},'Environment settings saved.',saved);
    else el('hardware-feedback').textContent = 'Settings are up to date.';
  });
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
