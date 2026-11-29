(() => {
  const field = id => document.getElementById(id);
  const day = 86400000;
  const campusCalendar = new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'Asia/Singapore', year: 'numeric', month: '2-digit', day: '2-digit'
  });
  const dateLabel = new Intl.DateTimeFormat('en-GB', {dateStyle: 'medium', timeZone: 'UTC'});
  const relative = new Intl.RelativeTimeFormat('en', {numeric: 'auto'});
  const workspaceDate = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Singapore', weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'
  });
  const todayOnCampus = () => campusCalendar.format(new Date());
  const daysFrom = (date, offset) => new Date(Date.parse(date) + day * offset).toISOString().slice(0, 10);
  const validDate = value => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value) &&
    Number.isFinite(Date.parse(value)) && daysFrom(value, 0) === value;

  function readStored(key) {
    try { return localStorage.getItem(key); } catch { return null; }
  }
  function save(key, value) {
    try { localStorage.setItem(key, value); return true; } catch { return false; }
  }

  const anchorKey = 'campus-waste-scenario-start-v2';
  let anchor = readStored(anchorKey);
  if (!validDate(anchor) || anchor > todayOnCampus()) {
    anchor = todayOnCampus();
    save(anchorKey, anchor);
  }
  const oldHistoryKey = 'campus-waste-preview-cleanings';
  const recordPrefix = 'campus-waste-cleaning-v2/';
  const currentPrefix = 'campus-waste-current-cleaning/';
  const streams = ['Paper', 'Metal', 'Plastic', 'General waste'];
  // Each location has fixed demonstration readings. Map coordinates use percentages of the atlas.
  function scenario(name, location, x, y, fill, moisture, air, gas, daysSinceClean) {
    return {name, location, x, y, fill, moisture, air, gas, daysSinceClean};
  }
  const bins = [
    scenario('Cafeteria', 'Courtyard entrance', 46, 57, [null, null, null, null], null, null, null, 8),
    scenario('Library', 'Main reading-room steps', 20, 30, [65, 18, 32, 26], 31, 'Good', 'Normal', 2),
    scenario('Engineering', 'Workshop courtyard', 56, 29, [74, 42, 54, 21], 38, 'Good', 'Normal', 4),
    scenario('Sports centre', 'East track gate', 92, 41, [19, 85, 93, 44], 35, 'Good', 'Normal', 3),
    scenario('Student centre', 'Atrium entrance', 19, 73, [42, 38, 55, 53], 40, 'Good', 'Normal', 1),
    scenario('Lakeside', 'Pond footbridge', 30, 53, [26, 30, 43, 32], 47, 'Good', 'Normal', 9),
    scenario('Auditorium', 'East courtyard', 69, 62, [47, 51, 62, 45], 41, 'Moderate', 'Normal', 3),
    scenario('Central gardens', 'Lawn junction', 46, 80, [21, 27, 31, 49], 55, 'Good', 'Normal', 5),
    scenario('North campus', 'Visitor entrance', 51, 10, [39, 27, 19, 22], 30, 'Good', 'Normal', 1),
    scenario('West campus', 'Shuttle stop', 8, 35, [30, 69, 83, 35], 39, 'Good', 'Normal', 6),
    scenario('Arts building', 'Terrace stairs', 25, 88, [82, 18, 37, 40], 37, 'Good', 'Normal', 2),
    scenario('Learning commons', 'South entrance', 76, 88, [53, 24, 41, 39], 36, 'Good', 'Normal', 4),
    scenario('Stadium stands', 'Spectator entrance', 71, 34, [23, 96, 81, 54], 45, 'Good', 'Normal', 4),
    scenario('Innovation lab', 'West lobby', 39, 30, [46, 29, 51, 27], 32, 'Good', 'Normal', 7),
    scenario('Garden pavilion', 'East garden path', 63, 75, [25, 30, 38, 78], 81, 'Poor', 'High', 2),
    scenario('Design studios', 'Service courtyard', 30, 23, [72, 27, 46, 35], 41, 'Good', 'Normal', 10),
    scenario('Science block', 'South workshop steps', 58, 44, [58, 36, 49, 34], 67, 'Good', 'Normal', 5),
    scenario('Residence hall', 'East walkway', 90, 68, [33, 61, 58, 85], 71, 'Moderate', 'Elevated', 6),
    scenario('South gate', 'Transit pickup', 57, 91, [28, 38, 57, 43], 43, 'Good', 'Normal', 3),
    scenario('Boathouse', 'West pond approach', 9, 58, [23, 32, 44, 28], 49, 'Good', 'Normal', 8)
  ];
  const binId = index => 'B' + String(index + 1).padStart(2, '0');
  const demoDates = bins.map(bin => {
    const last = daysFrom(anchor, -bin.daysSinceClean);
    return [last, daysFrom(last, -7)];
  });
  const sessionDates = bins.map(() => new Set());
  const sessionCurrent = new Map();
  let cleaningLogs;

  function loadHistory() {
    const today = todayOnCampus();
    const dates = sessionDates.map(values => new Set(values));
    const usable = date => validDate(date) && date <= today;
    let cafeteriaExamples = demoDates[0];
    // Only explicitly stored legacy entries are user history. The old B01
    // preview supplied 20 November separately as an example.
    try {
      const old = JSON.parse(readStored(oldHistoryKey));
      if (Array.isArray(old)) {
        if (usable('2026-11-20')) cafeteriaExamples = ['2026-11-20'];
        for (const date of old) if (usable(date)) dates[0].add(date);
      }
    } catch { /* Malformed legacy data does not affect individually stored records. */ }
    try {
      for (let n = 0; n < localStorage.length; n++) {
        const key = localStorage.key(n);
        if (!key?.startsWith(recordPrefix)) continue;
        const [id, date] = key.slice(recordPrefix.length).split('/');
        const index = bins.findIndex((_, i) => binId(i) === id);
        if (index >= 0 && usable(date)) dates[index].add(date);
      }
    } catch { /* In a storage-restricted browser, session records stay in memory. */ }
    cleaningLogs = dates.map((entries, index) => {
      const current = sessionCurrent.get(index) || readStored(currentPrefix + binId(index));
      if (usable(current)) entries.add(current);
      if (!entries.size) return {dates: index === 0 ? cafeteriaExamples : demoDates[index], example: true};
      // Older day-only records never stored submission order. Preserve their
      // previous chronological display until the operator explicitly sets a date.
      const ordered = [...entries].sort().reverse();
      if (usable(current)) return {dates: [current, ...ordered.filter(date => date !== current)], example: false};
      return {dates: ordered, example: false};
    });
  }
  const labels = {good: 'Good', attention: 'Attention', urgent: 'Urgent', unknown: 'Unknown'};
  let controllerSnapshot = null;
  function measurements() {
    if (!controllerSnapshot?.online || !Number.isFinite(controllerSnapshot.age_s) || controllerSnapshot.age_s > 10) return null;
    return controllerSnapshot.status?.telemetry ?? null;
  }
  function assess(index, today) {
    const bin = bins[index];
    const {dates, example} = cleaningLogs[index];
    const elapsed = index === 0 && example ? null : (Date.parse(today) - Date.parse(dates[0])) / day;
    const highest = Math.max(...bin.fill);
    const urgent = [];
    const attention = [];
    if (elapsed > 7) urgent.push('Cleaning overdue');
    else if (elapsed === 7) attention.push('Cleaning due today');
    if (index === 0) {
      const t = measurements();
      const config = controllerSnapshot?.status?.settings || {};
      const incomplete = !t || streams.some(k => !Number.isFinite(t.available?.[k])) ||
        !Number.isFinite(t.temperature_c) || !Number.isFinite(t.humidity_pct) || !['Normal','Elevated'].includes(t.gas_state);
      for (const k of streams) {
        const free = t?.available?.[k];
        if (!Number.isFinite(free)) continue;
        const fill = 100-free;
        if (fill >= (config.full_pct ?? 95)) urgent.push(k + ' full');
        else if (fill >= 80) attention.push(k + ' ' + Math.round(fill) + '% full');
      }
      if (t?.gas_state === 'Elevated') urgent.push('Elevated gas reading');
      if (Number.isFinite(t?.temperature_c) && t.temperature_c >= config.temp_high) urgent.push('High temperature');
      if (Number.isFinite(t?.humidity_pct) && t.humidity_pct >= config.rh_high) urgent.push('High humidity');
      const condition = urgent.length ? 'urgent' : attention.length ? 'attention' : incomplete ? 'unknown' : 'good';
      return {condition, dates: example ? [] : dates, example:false, elapsed, reasons:[...urgent,...attention,...(incomplete ? ['Some readings unavailable'] : [])]};
    }
    if (highest >= 80) {
      const stream = streams[bin.fill.indexOf(highest)];
      (highest >= 95 ? urgent : attention).push(stream + ' ' + highest + '% full');
    }
    if (bin.gas === 'High') urgent.push('High gas level');
    if (bin.gas === 'Elevated') attention.push('Elevated gas level');
    if (bin.air === 'Poor') urgent.push('Poor air quality');
    if (bin.air === 'Moderate') attention.push('Moderate air quality');
    if (bin.moisture >= 65) (bin.moisture >= 80 ? urgent : attention).push('Moisture ' + bin.moisture + '%');
    const condition = urgent.length ? 'urgent' : attention.length ? 'attention' : 'good';
    return {condition, dates, example, elapsed, reasons: [...urgent, ...attention]};
  }

  const layer = field('map-layer');
  function place(node, x, y) {
    node.style.left = x + '%';
    node.style.top = y + '%';
    layer.append(node);
  }
  for (const [name, x, y] of [
    ['Library', 15, 17], ['Engineering', 46, 18], ['Sports field', 82, 21],
    ['Cafeteria', 44, 46], ['Student centre', 14, 78], ['Central gardens', 46, 71]
  ]) {
    const label = document.createElement('span');
    label.className = 'map-label';
    label.textContent = name;
    label.dataset.location = name;
    label.setAttribute('aria-hidden', 'true');
    place(label, x, y);
  }

  let selected = 0;
  let zoom = 1;
  const viewport = field('atlas-scroll');
  const markers = bins.map((bin, index) => {
    const marker = document.createElement('button');
    marker.type = 'button';
    marker.className = 'marker';
    const pin = document.createElement('span');
    pin.className = 'map-pin';
    pin.setAttribute('aria-hidden', 'true');
    const name = document.createElement('span');
    name.className = 'pin-name';
    name.textContent = binId(index) + ' · ' + bin.name;
    name.setAttribute('aria-hidden', 'true');
    marker.append(pin, name);
    marker.setAttribute('aria-controls', 'selected-bin cleaning');
    marker.addEventListener('click', () => selectBin(index));
    place(marker, bin.x, bin.y);
    field('bin-list').add(new Option('', String(index)));
    return marker;
  });
  let labelFrame;
  function positionSelectedName() {
    if (labelFrame) return;
    labelFrame = requestAnimationFrame(() => {
      labelFrame = 0;
      const selectedMarker = markers[selected];
      const label = selectedMarker.querySelector('.pin-name');
      const {width, height} = label.getBoundingClientRect();
      if (!width || !height) return;
      const button = selectedMarker.getBoundingClientRect();
      const x = button.left + button.width / 2;
      const y = button.top + button.height / 2;
      const view = viewport.getBoundingClientRect();
      const others = markers.filter(pin => pin !== selectedMarker).map(pin => pin.getBoundingClientRect());
      const positions = [[17, -height / 2], [-width - 17, -height / 2], [-width / 2, -height - 21], [-width / 2, 17]];
      let best = Infinity;
      for (const [dx, dy] of positions) {
        const left = x + dx, top = y + dy, right = left + width, bottom = top + height;
        const overflow = Math.max(0, view.left - left, right - view.right) + Math.max(0, view.top - top, bottom - view.bottom);
        const overlap = others.reduce((sum, other) => sum +
          Math.max(0, Math.min(right, other.right) - Math.max(left, other.left)) *
          Math.max(0, Math.min(bottom, other.bottom) - Math.max(top, other.top)), 0);
        const score = overflow * 1000 + overlap;
        if (score < best) {
          best = score;
          label.style.setProperty('--dx', dx + 'px');
          label.style.setProperty('--dy', dy + 'px');
        }
        if (!score) break;
      }
    });
  }
  viewport.addEventListener('scroll', positionSelectedName, {passive:true});
  function centreSelected() {
    const bin = bins[selected];
    viewport.scrollLeft = layer.offsetWidth * bin.x / 100 - viewport.clientWidth / 2;
    viewport.scrollTop = layer.offsetHeight * bin.y / 100 - viewport.clientHeight / 2;
  }
  function sizeMap() {
    const fitsOnDesktop = window.matchMedia('(min-width:761px)').matches;
    const baseWidth = fitsOnDesktop ? Math.min(viewport.clientWidth, viewport.clientHeight * 2) :
      Math.max(viewport.clientWidth, viewport.clientHeight * 2, 550);
    const width = baseWidth * zoom;
    layer.style.width = Math.round(width) + 'px';
    layer.style.marginTop = Math.max(0, (viewport.clientHeight - width / 2) / 2) + 'px';
    field('pan-hint').hidden = width <= viewport.clientWidth + 1 && width / 2 <= viewport.clientHeight + 1;
    centreSelected();
    positionSelectedName();
  }
  function changeZoom(delta) {
    zoom = Math.min(2, Math.max(1, Math.round((zoom + delta) * 10) / 10));
    field('zoom-out').disabled = zoom === 1;
    field('zoom-in').disabled = zoom === 2;
    sizeMap();
  }
  field('zoom-in').addEventListener('click', () => changeZoom(0.5));
  field('zoom-out').addEventListener('click', () => changeZoom(-0.5));
  new ResizeObserver(sizeMap).observe(field('map'));
  changeZoom(0);

  const compartments = streams.map(name => {
    const card = field('compartment-template').content.firstElementChild.cloneNode(true);
    card.querySelector('h4').textContent = name;
    card.querySelector('.space-meter').setAttribute('aria-label', name + ' compartment available space');
    field('compartments').append(card);
    return card;
  });

  function render() {
    const today = todayOnCampus();
    field('workspace-date').textContent = workspaceDate.format(new Date());
    field('workspace-date').dateTime = today;
    const states = bins.map((_, i) => assess(i, today));
    let overdue = 0;
    for (const [index, state] of states.entries()) {
      const marker = markers[index];
      const active = index === selected;
      const title = binId(index) + ' · ' + bins[index].name + ' · ' + labels[state.condition];
      marker.title = title;
      marker.dataset.condition = state.condition;
      marker.dataset.location = bins[index].name;
      marker.classList.toggle('selected', active);
      marker.setAttribute('aria-pressed', String(active));
      marker.setAttribute('aria-label', title);
      field('bin-list').options[index].text = title;
      if (state.elapsed > 7) overdue++;
    }
    field('overdue-count').textContent = String(overdue);
    field('location-count').textContent = String(bins.length);
    field('overdue-label').textContent = overdue === 1 ? 'bin overdue for cleaning' : 'bins overdue for cleaning';
    field('collection-service').classList.toggle('clear', overdue === 0);
    field('bin-list').value = String(selected);
    const bin = bins[selected];
    for (const label of layer.querySelectorAll('.map-label')) label.hidden = label.dataset.location === bin.name;
    positionSelectedName();
    const state = states[selected];
    field('bin-id').textContent = binId(selected);
    field('bin-name').textContent = bin.name;
    field('bin-location').textContent = bin.location;
    field('bin-state').textContent = selected === 0 ? 'Hardware station' : 'Simulated station';
    field('camera-jump').hidden = selected !== 0;
    field('cleaning-bin').textContent = binId(selected) + ' · ' + bin.name;
    const actual = selected === 0;
    const t = measurements();
    const reading = (value, unit) => Number.isFinite(value) ? Number(value.toFixed(1)) + unit : 'Unknown';
    field('moisture-label').textContent = actual ? 'Humidity' : 'Moisture';
    field('air-label').textContent = actual ? 'Temperature' : 'Air quality';
    field('gas-label').textContent = actual ? 'Gas sensor' : 'Gas level';
    field('moisture').textContent = actual ? reading(t?.humidity_pct, '% RH') : bin.moisture + '%';
    field('air').textContent = actual ? reading(t?.temperature_c, ' °C') : bin.air;
    field('gas').textContent = actual ? t?.gas_state || 'Unknown' : bin.gas;
    field('bin-freshness').textContent = !actual ? 'Simulated sensor readings' : t
      ? 'Controller reading · ' + Math.ceil(controllerSnapshot.age_s) + ' s ago'
      : controllerSnapshot?.paired ? 'Controller readings unavailable or stale' : controllerSnapshot?.error || 'Waiting for a paired controller';
    field('bin-condition').dataset.condition = state.condition;
    field('condition-title').textContent = labels[state.condition];
    field('condition-reason').textContent = state.reasons.length ? state.reasons.join(' · ') : 'Readings in range and cleaning up to date.';
    const available = actual ? streams.map(k => t?.available?.[k]) : bin.fill.map(n => 100-n);
    available.forEach((value, i) => {
      const card = compartments[i];
      const meter = card.querySelector('.space-meter');
      if (!Number.isFinite(value)) {
        meter.style.setProperty('--available','0%');
        meter.hidden = true;
        meter.removeAttribute('aria-valuenow');
        meter.removeAttribute('aria-valuetext');
        card.querySelector('.space-value strong').textContent = '—';
        card.querySelector('.occupied').textContent = 'Unknown';
        return;
      }
      meter.hidden = false;
      const free = Math.round(value);
      const fill = 100 - free;
      meter.style.setProperty('--available', free + '%');
      meter.setAttribute('aria-valuenow', free);
      meter.setAttribute('aria-valuetext', free + '% available, ' + fill + '% filled');
      card.querySelector('.space-value strong').textContent = free + '%';
      card.querySelector('.occupied').textContent = fill + '% filled';
    });

    const latest = state.dates[0];
    const isOverdue = state.elapsed > 7;
    field('cleaning-date').max = today;
    if (!latest) {
      field('cleaning-state').textContent = 'No cleaning recorded';
      field('cleaning-status').classList.remove('current');
      field('next-due').textContent = '—';
      field('record-count').textContent = '0 records';
      field('last-cleaned').textContent = 'Choose a date to register the first cleaning.';
      field('history').replaceChildren();
      return;
    }
    field('cleaning-state').textContent = isOverdue ? 'Cleaning overdue' : state.elapsed === 7 ? 'Cleaning due today' : 'Cleaning up to date';
    field('cleaning-status').classList.toggle('current', state.elapsed < 7);
    field('next-due').textContent = dateLabel.format(new Date(daysFrom(latest, 7)));
    const recordLabel = state.example ? 'example' : 'record';
    field('record-count').textContent = state.dates.length + ' ' + recordLabel + (state.dates.length === 1 ? '' : 's');
    const timing = relative.format(-state.elapsed, 'day');
    field('last-cleaned').textContent = 'Last cleaned ' + dateLabel.format(new Date(latest)) + ' · ' + timing + (state.example ? ' · example' : '');
    field('history').replaceChildren(...state.dates.map(date => {
      const entry = document.createElement('li');
      const timestamp = document.createElement('time');
      timestamp.dateTime = date;
      timestamp.textContent = dateLabel.format(new Date(date));
      entry.append(state.example ? 'Example cleaning' : 'Cleaning recorded', timestamp);
      return entry;
    }));
  }

  let campusDay = todayOnCampus();
  let dateEdited = false;
  let midnightTimer;
  function selectBin(index) {
    selected = index;
    dateEdited = false;
    field('feedback').textContent = '';
    field('cleaning-date').value = todayOnCampus();
    render();
  }
  field('bin-list').addEventListener('change', event => {
    selectBin(Number(event.target.value));
    centreSelected();
  });
  field('cleaning-date').addEventListener('input', event => {
    dateEdited = true;
    const date = event.target.value;
    field('feedback').textContent = validDate(date) && date <= todayOnCampus()
      ? 'Mark as cleaned to use ' + dateLabel.format(new Date(date)) + '.' : '';
  });
  field('cleaning-form').addEventListener('submit', event => {
    event.preventDefault();
    const date = field('cleaning-date').value;
    if (!validDate(date) || date > todayOnCampus()) return;
    const id = binId(selected);
    // Each date has its own durable history entry, so concurrent tabs cannot
    // overwrite each other's history. The last pointer write wins for this bin,
    // including when the chosen date is already in the log.
    const historySaved = save(recordPrefix + id + '/' + date, '1');
    if (!historySaved) sessionDates[selected].add(date);
    const currentSaved = save(currentPrefix + id, date);
    if (currentSaved) sessionCurrent.delete(selected);
    else sessionCurrent.set(selected, date);
    dateEdited = true;
    field('feedback').textContent = 'Last cleaning set to ' + dateLabel.format(new Date(date)) + ' for ' + id +
      (historySaved && currentSaved ? '.' : ' in this session.');
    loadHistory();
    render();
  });
  function refreshCalendar() {
    const today = todayOnCampus();
    if (today !== campusDay && !dateEdited) field('cleaning-date').value = today;
    campusDay = today;
    loadHistory();
    render();
    clearTimeout(midnightTimer);
    const midnight = Date.parse(daysFrom(today, 1) + 'T00:00:00+08:00');
    midnightTimer = setTimeout(refreshCalendar, Math.max(1, midnight - Date.now()));
  }
  window.addEventListener('storage', event => {
    if (event.key?.startsWith(currentPrefix)) {
      const index = bins.findIndex((_, i) => currentPrefix + binId(i) === event.key);
      sessionCurrent.delete(index);
    }
    if (!event.key || event.key === oldHistoryKey || event.key.startsWith(recordPrefix) || event.key.startsWith(currentPrefix)) {
      refreshCalendar();
    }
  });
  window.addEventListener('focus', refreshCalendar);
  window.addEventListener('pageshow', refreshCalendar);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshCalendar(); });
  field('cleaning-date').value = campusDay;
  window.addEventListener('campus-controller', event => {
    controllerSnapshot = event.detail;
    render();
  });
  refreshCalendar();
})();
