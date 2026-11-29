(() => {
  const el = id => document.getElementById(id);
  const source = el('vision-source');
  const canvas = el('vision-canvas');
  const context = canvas.getContext('2d');
  const sliders = [...el('vision-confidence-settings').querySelectorAll('input[data-category]')];
  const defaultPercent = 38;
  const thresholdKey = 'campus-waste.vision.category-confidence-percentages';
  const legacyThresholdKey = 'campus-waste.vision.min-confidence';
  const isServed = ['http:', 'https:'].includes(location.protocol);
  const categories = new Set(['Plastic', 'Paper', 'Metal', 'General waste']);
  const isFallback = item => item.category === 'General waste' &&
    (item.routing_reason === 'ambiguous' || item.routing_reason === 'below_threshold');
  const displayScore = value => value >= 0.995 && value < 1 ? '>99%' : Math.round(value * 100) + '%';
  const sourceLabels = {sample: 'Reference photo', upload: 'Uploaded image', wifi: 'ESP32-CAM · Wi-Fi', usb: 'ESP32-CAM · USB'};
  const actions = {sample: 'Analyze photo', upload: 'Analyze photo', usb: 'Start USB camera', wifi: 'Start Wi-Fi camera'};
  const sceneLabels = {
    calibrating: 'Learning background · keep the area clear briefly',
    recalibrating: 'Relearning background · keep the area clear briefly',
    ready: 'Ready for an item',
    foreground: 'Item in view',
    searching: 'Change in view · looking for an item'
  };
  const previewGateLabels = {
    controller_offline: 'Gates paused · controller offline',
    controller_unpaired: 'Gates paused · controller unpaired',
    calibration: 'Gates paused · calibration mode',
    motor_test: 'Gates paused · motor test in Serial Monitor',
    assignment_setup: 'Gates paused · assign compartments in Hardware'
  };
  const staleFrameMs = 2400;
  const samplePhotos = {
    can: '/vision-sample.jpg',
    paper: '/test-photos/newspaper.jpg',
    'crushed-paper': '/test-photos/crushed-paper.jpg',
    plastic: '/test-photos/plastic-bottle.jpg',
    food: '/test-photos/orange-peel.jpg'
  };
  let cameraAddressEdited = false;
  let pairedCameraUrl = '';
  let stationPaired = false;
  let confirmedReading = null;
  let settingsChangeUntil = 0;
  let lastWorkingAddress = '';
  try { lastWorkingAddress = localStorage.getItem('campus-waste-wifi-url') || ''; } catch {}
  let controller = null;
  let revision = 0;
  let still = null;
  let stillImage = null;
  let lastItem = null;
  let agreements = 0;
  let categoryMinimums;
  let retestTimer = null;
  let testedStill = false;
  let photoTurns = 0;
  let displayedFrame = null;
  const frameTimes = [];
  class FrameUnavailable extends Error {}

  async function refreshPairedAddress(request, signal) {
    if (cameraAddressEdited || request !== revision) return;
    const address = el('vision-url');
    if (!address.value) address.value = lastWorkingAddress;
    const timeout = AbortSignal.timeout(2200);
    try {
      const response = await fetch('/api/wifi-camera', {
        cache: 'no-store', signal: signal ? AbortSignal.any([signal, timeout]) : timeout
      });
      if (!response.ok) return;
      const {url} = await response.json();
      if (request === revision && !cameraAddressEdited && !signal?.aborted && url) { pairedCameraUrl = url; address.value = url; }
    } catch { /* A previously paired address remains usable while the service reconnects. */ }
  }

  function status(text) {
    if (el('vision-status').textContent !== text) el('vision-status').textContent = text;
  }

  function setActions(running) {
    el('vision-run').disabled = !isServed || running || (['sample', 'upload'].includes(source.value) && !still);
    el('vision-run').textContent = running ? (['wifi','usb'].includes(source.value) ? 'Camera running' : 'Analyzing…') : actions[source.value];
    el('vision-stop').hidden = !running;
    el('vision-reset-background').hidden = !running || !['wifi','usb'].includes(source.value);
    if (!running) showScene(null);
    el('vision-form').setAttribute('aria-busy', String(running));
  }

  function showScene(scene) {
    const label = sceneLabels[scene] || '';
    el('vision-scene-row').hidden = !label;
    if (el('vision-scene').textContent !== label) el('vision-scene').textContent = label;
  }

  function newSceneSession() {
    if (typeof crypto.randomUUID === 'function') return crypto.randomUUID();
    // getRandomValues also works on a plain HTTP camera hotspot.
    return Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join('');
  }

  function cancel() {
    clearTimeout(retestTimer);
    revision++;
    controller?.abort();
    controller = null;
    clearResults();
    setActions(false);
  }

  function clearResults() {
    lastItem = null;
    agreements = 0;
    confirmedReading = null;
    el('vision-disposition-row').hidden = true;
    frameTimes.length = 0;
    for (const id of ['detected', 'route', 'confidence', 'vision-speed', 'vision-fps']) el(id).textContent = '—';
  }

  function updateFrameRate(now) {
    frameTimes.push(now);
    if (frameTimes.length > 12) frameTimes.shift();
    const duration = now - frameTimes[0];
    if (duration > 0) el('vision-fps').textContent = ((frameTimes.length - 1) * 1000 / duration).toFixed(1) + ' FPS';
  }

  function clearFrame(message) {
    displayedFrame = null;
    canvas.hidden = true;
    el('vision-placeholder').hidden = false;
    el('vision-placeholder').textContent = message;
  }

  function decodeImage(url) {
    const image = new Image();
    image.src = url;
    return image.decode().then(() => image);
  }

  function draw(image, detections = []) {
    displayedFrame = image;
    const scale = Math.min(1, 1280 / Math.max(image.width, image.height));
    const width = Math.max(1, Math.round(image.width * scale));
    const height = Math.max(1, Math.round(image.height * scale));
    if (canvas.width !== width) canvas.width = width;
    if (canvas.height !== height) canvas.height = height;
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    // Keep annotations legible in screen pixels even when a portrait frame is letterboxed.
    const viewport = canvas.parentElement;
    const displayScale = Math.min(viewport.clientWidth / width, viewport.clientHeight / height) || 1;
    const px = 1 / displayScale;
    const fontSize = Math.min(18, Math.max(14, viewport.clientWidth * 0.038)) * px;
    context.font = '650 ' + fontSize + 'px "Instrument Sans", "Segoe UI", sans-serif';
    context.textBaseline = 'middle';
    context.lineJoin = 'round';
    for (const item of detections) {
      const [x1, y1, x2, y2] = item.box.map(v => Math.max(0, Math.min(1, v)));
      const x = x1 * canvas.width;
      const y = y1 * canvas.height;
      const boxWidth = (x2 - x1) * canvas.width;
      const boxHeight = (y2 - y1) * canvas.height;
      context.lineWidth = 5 * px;
      context.strokeStyle = '#203526';
      context.strokeRect(x, y, boxWidth, boxHeight);
      context.lineWidth = 2.8 * px;
      context.strokeStyle = item.checking ? '#e5e9e1' : '#e0f59b';
      context.strokeRect(x, y, boxWidth, boxHeight);
      const text = item.checking ? 'Checking item' : isFallback(item) ? 'General waste · fallback' :
        Number.isFinite(item.confidence) ? item.category + ' ' + displayScore(item.confidence) : item.category;
      const labelWidth = Math.min(canvas.width, context.measureText(text).width + 12 * px);
      const labelHeight = Math.min(canvas.height, fontSize + 8 * px);
      const left = Math.max(0, Math.min(x, canvas.width - labelWidth));
      const preferredTop = y >= labelHeight + 2 * px ? y - labelHeight - 2 * px : y + 2 * px;
      const top = Math.max(0, Math.min(preferredTop, canvas.height - labelHeight));
      context.fillStyle = '#192f22';
      context.beginPath();
      context.roundRect(left, top, labelWidth, labelHeight, 4 * px);
      context.fill();
      context.fillStyle = '#f4ffdc';
      context.fillText(text, left + 6 * px, top + labelHeight / 2, Math.max(1, labelWidth - 12 * px));
    }
    canvas.hidden = false;
    el('vision-placeholder').hidden = true;
  }

  function rotatePhoto(image, turns) {
    const rotated = document.createElement('canvas');
    const scale = Math.min(1, 1280 / Math.max(image.naturalWidth, image.naturalHeight));
    const width = Math.max(1, Math.round(image.naturalWidth * scale));
    const height = Math.max(1, Math.round(image.naturalHeight * scale));
    rotated.width = turns % 2 ? height : width;
    rotated.height = turns % 2 ? width : height;
    const brush = rotated.getContext('2d');
    brush.translate(rotated.width / 2, rotated.height / 2);
    brush.rotate(turns * Math.PI / 2);
    brush.drawImage(image, -width / 2, -height / 2, width, height);
    return rotated;
  }

  // Always start from the source photo to avoid accumulating rotation artifacts.
  async function prepareStill(turns = 0, retest = false) {
    cancel();
    testedStill = false;
    const request = revision;
    const originalMinimums = categoryMinimums;
    still = null;
    stillImage = null;
    photoTurns = turns;
    el('vision-rotate').hidden = true;
    const kind = source.value;
    el('vision-caption').textContent = sourceLabels[kind] + (turns ? ' · ' + (turns * 90) + '°' : '');
    el('vision-fps-row').hidden = kind !== 'wifi' && kind !== 'usb';
    el('vision-credit').hidden = kind !== 'sample';
    for (const [mode, field] of [['sample','sample'], ['upload','upload'], ['usb','port'], ['wifi','url']]) {
      const active = kind === mode;
      el('vision-' + mode + '-field').hidden = !active;
      el('vision-' + field).disabled = !active;
      el('vision-' + field).required = active;
    }
    setActions(false);
    if (!isServed) {
      el('vision-local-note').hidden = false;
      clearFrame('Local vision server required');
      status('Open the local dashboard to use waste recognition.');
      return;
    }
    if (kind === 'wifi' || kind === 'usb') {
      clearFrame('Waiting for camera');
      if (kind === 'usb') {
        status('Connect the programmed camera board and choose its serial port.');
        return;
      }
      const address = el('vision-url');
      await refreshPairedAddress(request);
      if (request !== revision) return;
      status(address.value
        ? 'Ready to start the Wi-Fi camera.'
        : 'Enter the camera’s local snapshot or MJPEG address. The laptop must be able to reach its Wi-Fi network.');
      return;
    }
    const file = el('vision-upload').files[0];
    if (kind === 'upload' && !file) {
      clearFrame('Choose an image');
      status('Choose a JPEG, PNG or WebP image of one waste item.');
      return;
    }
    clearFrame('Loading image…');
    let url = '';
    try {
      if (kind === 'upload' && file.size > 16 * 1024 * 1024) throw new Error('Choose an image smaller than 16 MB.');
      let input = file;
      if (kind === 'sample') {
        const photo = await fetch(samplePhotos[el('vision-sample').value]);
        if (!photo.ok) throw new Error('This sample photo could not be loaded.');
        input = await photo.blob();
      }
      url = URL.createObjectURL(input);
      const image = await decodeImage(url);
      if (request !== revision) return;
      const view = turns ? rotatePhoto(image, turns) : image;
      draw(view);
      const canSendOriginal = input.size <= 12 * 1024 * 1024 &&
        image.naturalWidth * image.naturalHeight <= 24000000 &&
        ['image/jpeg','image/png','image/webp','image/bmp'].includes(input.type);
      const payload = canSendOriginal ? input : await new Promise(resolve =>
        rotatePhoto(image, 0).toBlob(resolve, 'image/png'));
      if (request !== revision) return;
      if (!payload) throw new Error('Could not prepare this image.');
      still = payload;
      stillImage = view;
      el('vision-rotate').hidden = false;
      status('Ready to analyze this photo. Photo tests leave the gates idle.');
    } catch (error) {
      if (request !== revision) return;
      clearFrame('Image unavailable');
      status(error instanceof Error && error.name !== 'EncodingError' ? error.message : 'Could not read this image. Choose a JPEG, PNG or WebP file.');
    } finally {
      if (url) URL.revokeObjectURL(url);
      if (request === revision) setActions(false);
    }
    if ((retest || originalMinimums !== categoryMinimums) && request === revision && still) el('vision-form').requestSubmit();
  }

  function sameLocation(a, b) {
    const width = Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0]));
    const height = Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]));
    const intersection = width * height;
    const union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - intersection;
    return union > 0 && intersection / union >= 0.25;
  }

  function renderDecision(result, items, kind, scene) {
    const decision = result.sorting;
    const final = ['confirmed','blocked'].includes(decision.phase);
    const empty = (scene === 'ready' || scene === 'foreground') && !items.length && result.status !== 'multiple';
    const material = categories.has(decision.material) ? decision.material : null;
    const destination = !decision.preview && categories.has(decision.destination) ? decision.destination : null;
    const current = scene === 'foreground' && result.status === 'single' && result.detections.length === 1 && items.length === 1 ? items[0] : null;
    const tracking = current && lastItem && sameLocation(current.box, lastItem.box);
    const item = final && current?.category === material ? current : null;
    if (!final || empty) confirmedReading = null;
    else if (item && confirmedReading?.category !== material) confirmedReading = item;
    else if (!confirmedReading && tracking && lastItem.category === material) confirmedReading = lastItem;
    el('vision-speed').textContent = Math.round(result.elapsed_ms) + ' ms';
    const labels = {checking:'Checking item',calibrating:'Learning background',ready:'No item detected',multiple:'Multiple items'};
    const paused = scene === 'ready' && !result.detections.length ? 'No item detected' :
      ['calibrating','recalibrating'].includes(scene) ? 'Learning background' : 'Sorting paused';
    el('detected').textContent = empty ? 'No item detected' : final ? material || paused : labels[decision.phase] || 'Waiting for controller';
    el('route').textContent = final && !empty && destination ? destination : '—';
    const score = final && confirmedReading?.category === material ? confirmedReading : null;
    el('confidence').textContent = score ? isFallback(score) ? 'Fallback' : displayScore(score.confidence) : '—';
    el('vision-disposition-row').hidden = false;
    const held = decision.phase === 'blocked';
    el('vision-disposition').textContent = decision.preview ? previewGateLabels[decision.preview_reason] || 'Gates paused · camera preview' :
      kind === 'usb' ? 'Preview only' : held ? 'Held' : decision.actuated ? (empty ? 'Last gate command accepted' : 'Gate accepted') : 'No gate command';
    const fallback = {ready:'Place one item in the sorting area when you’re ready.',multiple:'Place one item at a time.',
      calibrating:'Keep the sorting area clear for a moment.',confirmed:'Material confirmed.',blocked:'Holding this item.'};
    if (empty && scene === 'foreground') {
      status('Hold one item in view so the camera can identify it.');
    } else if (empty && final && material) {
      status('The item has left the camera view.');
    } else if (decision.phase === 'checking') {
      const seconds = Number.isFinite(decision.remaining_ms) ? Math.max(0,Math.ceil(decision.remaining_ms / 1000)) : 4;
      status('Keep the item in view · ' + seconds + ' s remaining.');
    } else {
      const overflow = final && destination && material && destination !== material;
      const note = decision.preview && decision.phase === 'confirmed' && material ? material + ' confirmed in camera preview.' :
        decision.message || fallback[decision.phase] || 'Waiting for sorting status.';
      status(overflow && !note.toLowerCase().includes('overflow') ? 'Overflow to ' + destination + '. ' + note : note);
    }
    if (decision.phase === 'checking') {
      lastItem = current;
      return current ? [{box:current.box, checking:true}] : [];
    }
    if (final && material && (item || tracking)) {
      lastItem = current;
      return [{box:current.box, category:material, confidence:score?.confidence, routing_reason:score?.routing_reason}];
    }
    lastItem = null;
    return [];
  }

  function renderResult(result, items, live, scene) {
    el('vision-speed').textContent = Math.round(result.elapsed_ms) + ' ms';
    if ((scene && scene !== 'foreground') || result.status !== 'single' || items.length !== 1 || result.detections.length !== 1) {
      lastItem = null;
      agreements = 0;
      for (const id of ['detected', 'route', 'confidence']) el(id).textContent = '—';
      if (scene === 'calibrating' || scene === 'recalibrating') {
        el('detected').textContent = 'Learning background';
        status('Keep the sorting area clear for a moment.');
        return;
      }
      if (scene === 'ready' || (scene === 'foreground' && !items.length && result.status !== 'multiple')) {
        el('detected').textContent = 'No item detected';
        status(scene === 'foreground' ? 'Hold one item in view so the camera can identify it.' : 'Place one item in the sorting area when you’re ready.');
        return;
      }
      if (result.status === 'none' && result.detections.length === 0) {
        el('detected').textContent = 'No item detected';
        status('Place one item in view to get a bin suggestion.');
        return;
      }
      const multiple = result.status === 'multiple';
      el('detected').textContent = multiple ? 'Multiple items' : 'Needs review';
      status(multiple ? 'Multiple items in view. Place one item in front of the camera.' :
        'Manual review needed. Try another angle or check the bin guide.');
      return;
    }
    const item = items[0];
    const prompt = item.matched_prompt;
    el('detected').textContent = !isFallback(item) && typeof prompt === 'string' && prompt.length
      ? prompt.charAt(0).toUpperCase() + prompt.slice(1) : item.category;
    el('confidence').textContent = isFallback(item) ? 'Fallback' : displayScore(item.confidence);
    agreements = (lastItem && lastItem.category === item.category && sameLocation(lastItem.box, item.box)) ? Math.min(3, agreements + 1) : 1;
    lastItem = item;
    const stable = !live || agreements === 3;
    el('route').textContent = stable ? item.category : '—';
    if (stable && isFallback(item)) {
      let message = 'The material is uncertain.';
      if (item.candidate_prompt && Number.isFinite(item.prompt_min_confidence)) {
        const name = item.candidate_prompt.charAt(0).toUpperCase() + item.candidate_prompt.slice(1);
        const score = Number((item.model_confidence * 100).toFixed(2));
        message = `${name} scored ${score}%. This match requires at least ${displayScore(item.prompt_min_confidence)}.`;
      } else if (item.routing_reason === 'below_threshold' && categories.has(item.model_category)) {
        message = item.model_category + ' scored ' + Number((item.model_confidence * 100).toFixed(2)) + '%, below its selected minimum.';
      }
      status(message + (live ? ' General waste suggested.' : ' General waste suggested. Photo preview only.'));
    } else {
      status(!live ? 'Photo analyzed · preview only.' : stable ? 'Consistent across three camera frames.' : 'Checking for a stable result · ' + agreements + ' of 3 frames.');
    }
  }

  function pauseRetry(delay, signal) {
    return new Promise((resolve, reject) => {
      signal.throwIfAborted();
      const timer = setTimeout(() => {
        signal.removeEventListener('abort', abort);
        resolve();
      }, delay);
      function abort() {
        clearTimeout(timer);
        reject(signal.reason);
      }
      signal.addEventListener('abort', abort, {once: true});
    });
  }

  function markFrameGap(kind, message) {
    clearResults();
    showScene(null);
    if (displayedFrame && !canvas.hidden) {
      draw(displayedFrame);
      el('vision-caption').textContent = sourceLabels[kind] + ' · Last received frame';
    } else {
      clearFrame('Waiting for camera');
    }
    status(message);
  }

  async function infer(kind, signal, minimums, sceneSession) {
    const live = kind === 'usb' || kind === 'wifi';
    const endpoint = kind === 'usb' ? 'usb' : kind === 'wifi' ? 'camera' : 'detect';
    const payload = kind === 'usb' ? {port: el('vision-port').value.trim().toUpperCase()} : {url: el('vision-url').value.trim()};
    if (live) payload.scene_session = sceneSession;
    let delay = 200;
    for (;;) {
      if (minimums !== categoryMinimums) return null;
      const response = await fetch('/api/' + endpoint, {
        method: 'POST',
        headers: {
          'Content-Type': live ? 'application/json' : still.type,
          'X-Min-Confidence': String(defaultPercent / 100),
          'X-Category-Confidence': JSON.stringify(minimums),
          ...(!live && photoTurns ? {'X-Photo-Quarter-Turns': String(photoTurns)} : {})
        },
        body: live ? JSON.stringify(payload) : still,
        signal
      });
      signal.throwIfAborted();
      if (minimums !== categoryMinimums) return null;
      if (live && (response.status === 408 || response.status >= 500)) {
        const body = await response.json().catch(() => ({}));
        throw new FrameUnavailable(body.error || 'The camera service is temporarily unavailable.');
      }
      if (response.status === 429) {
        if (live) markFrameGap(kind, 'The detector is busy. Retrying…');
        else { clearResults(); status('The detector is busy. Retrying…'); }
        const retryAfter = Number(response.headers.get('retry-after')) * 1000;
        await pauseRetry(Math.max(delay, Number.isFinite(retryAfter) ? retryAfter : 0), signal);
        delay = Math.min(2000, delay * 2);
        continue;
      }
      if (!(response.headers.get('content-type') || '').includes('application/json')) throw new Error('The vision server did not return a result. Open the local dashboard and try again.');
      let result;
      try {
        result = await response.json();
      } catch (error) {
        if (live && response.ok) throw new FrameUnavailable('The camera response was incomplete.');
        throw error;
      }
      signal.throwIfAborted();
      if (!response.ok) {
        if (kind === 'wifi' && !cameraAddressEdited && response.status === 403 && result.error === 'Use the camera address paired on the laptop.') {
          throw new FrameUnavailable('The paired camera address changed.');
        }
        // Earlier camera services also reported truncated JPEGs and serial disconnects as 400.
        const transient = /incomplete (?:jpeg|frame)|no jpeg available|failed its checksum|^cannot read COM\d|choose a readable jpeg|invalid jpeg size/i;
        if (live && response.status === 400 && transient.test(result.error)) throw new FrameUnavailable(result.error);
        throw new Error(result.error || 'Vision test failed.');
      }
      if (live && (!result || !Array.isArray(result.detections) || typeof result.image !== 'string')) {
        throw new FrameUnavailable('The camera response was incomplete.');
      }
      if (kind === 'wifi' && payload.url !== lastWorkingAddress) {
        lastWorkingAddress = payload.url;
        try { localStorage.setItem('campus-waste-wifi-url', lastWorkingAddress); } catch {}
      }
      return result;
    }
  }

  el('vision-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (!isServed || controller) return;
    const kind = source.value;
    const live = kind === 'wifi' || kind === 'usb';
    if (!live && !still) return;
    cancel();
    testedStill = !live;
    const request = revision;
    controller = new AbortController();
    const {signal} = controller;
    const sceneSession = live ? newSceneSession() : null;
    setActions(true);
    if (live) showScene('calibrating');
    if (stillImage) draw(stillImage);
    status(live ? 'Waiting for a camera frame and the detector…' : 'Running the detector…');
    let retryDelay = 350;
    let lastPairLookup = -Infinity;
    try {
      if (kind === 'wifi' && !cameraAddressEdited) {
        await refreshPairedAddress(request, signal);
        if (request !== revision) return;
      }
      while (request === revision) {
        const minimums = categoryMinimums;
        let result;
        let frame;
        let staleTimer;
        let deadlineTimer;
        const attempt = live ? new AbortController() : null;
        const attemptSignal = live ? AbortSignal.any([signal, attempt.signal]) : signal;
        try {
          if (live) {
            staleTimer = setTimeout(() => {
              if (request === revision && minimums === categoryMinimums) markFrameGap(kind, 'Waiting for a fresh camera frame…');
            }, staleFrameMs);
            // A serial handshake or a server queue can legitimately last several seconds.
            deadlineTimer = setTimeout(() => attempt.abort(new DOMException('Camera request timed out.', 'TimeoutError')), 20000);
          }
          result = await infer(kind, attemptSignal, minimums, sceneSession);
          if (request !== revision) return;
          if (minimums !== categoryMinimums) continue;
          if (!Object.keys(minimums).every(category => result.category_confidence?.[category] === minimums[category])) {
            const validStationSettings = kind === 'wifi' && result.sorting && [...categories].every(k =>
              Number.isFinite(result.category_confidence?.[k]) && result.category_confidence[k] >= .18 && result.category_confidence[k] <= 1);
            if (!validStationSettings) throw new Error('The vision server did not confirm the category thresholds. Check the local service and try again.');
            if (Date.now() >= settingsChangeUntil) {
              el('threshold-station-status').textContent = 'Live sorting uses the station’s saved thresholds. Apply these browser settings to change them.';
            }
          }
          try {
            frame = await decodeImage(result.image);
          } catch (error) {
            if (live) throw new FrameUnavailable('The camera frame could not be decoded.');
            throw error;
          }
          attemptSignal.throwIfAborted();
        } catch (error) {
          if (request !== revision) return;
          if (minimums !== categoryMinimums) continue;
          if (!live || !(error instanceof FrameUnavailable || error instanceof TypeError ||
              error.name === 'TimeoutError' || attempt.signal.aborted)) throw error;
          clearTimeout(staleTimer);
          clearTimeout(deadlineTimer);
          const reason = error instanceof TypeError ? 'Connection to the dashboard was interrupted.' : error.message;
          markFrameGap(kind, reason + ' Reconnecting automatically…');
          if (kind === 'wifi' && !cameraAddressEdited && performance.now() - lastPairLookup >= 3000) {
            lastPairLookup = performance.now();
            await refreshPairedAddress(request, signal);
          }
          await pauseRetry(retryDelay, signal);
          retryDelay = Math.min(3000, retryDelay * 2);
          continue;
        } finally {
          clearTimeout(staleTimer);
          clearTimeout(deadlineTimer);
        }
        if (request !== revision) return;
        if (minimums !== categoryMinimums) continue;
        retryDelay = 350;
        const sceneValue = result.live_scene?.state ?? result.live_scene?.status ?? result.live_scene;
        const scene = live && Object.hasOwn(sceneLabels, sceneValue) ? sceneValue : null;
        const acceptedMinimums = kind === 'wifi' && result.sorting ? result.category_confidence : minimums;
        const items = scene && scene !== 'foreground' ? [] : result.detections.filter(item =>
          categories.has(item.category) && Number.isFinite(item.confidence) &&
          (isFallback(item) || item.confidence >= acceptedMinimums[item.category]) &&
          Array.isArray(item.box) && item.box.length === 4 && item.box.every(Number.isFinite)
        );
        const readyToPaint = performance.now();
        if (live) await new Promise(requestAnimationFrame);
        if (request !== revision) return;
        if (minimums !== categoryMinimums) continue;
        if (live && performance.now() - readyToPaint >= staleFrameMs) {
          markFrameGap(kind, 'Waiting for a fresh camera frame…');
          continue;
        }
        if (live && result.sorting) {
          const confirmed = renderDecision(result, items, kind, scene);
          draw(frame, confirmed);
        } else {
          draw(frame, items);
          renderResult(result, items, live, scene);
        }
        if (live) {
          showScene(scene === 'foreground' && !items.length ? 'searching' : result.sorting?.phase === 'ready' ? 'ready' : scene);
          el('vision-caption').textContent = sourceLabels[kind] + ' · ' + new Date().toLocaleTimeString();
          updateFrameRate(performance.now());
        } else break;
      }
    } catch (error) {
      if (request !== revision) return;
      clearResults();
      if (live) clearFrame('Camera unavailable');
      status(error instanceof TypeError ? 'Connection lost. Check the local server and try again.' : error.message);
    } finally {
      if (request === revision) {
        controller = null;
        setActions(false);
      }
    }
  });
  el('vision-reset-background').addEventListener('click', async () => {
    if (!controller || !['usb', 'wifi'].includes(source.value)) return;
    cancel();
    if (displayedFrame) draw(displayedFrame);
    if (source.value === 'wifi' && stationPaired && el('vision-url').value === pairedCameraUrl) {
      const request = revision;
      status('Resetting the station background…');
      try {
        const response = await fetch('/api/hardware/reset-background',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}',signal:AbortSignal.timeout(5000)});
        if (!response.ok) throw new Error();
      } catch {
        if (request === revision) status('Background reset could not be confirmed. Start the camera to reconnect.');
        return;
      }
      if (request !== revision) return;
    }
    el('vision-form').requestSubmit();
    el('vision-reset-background').focus({preventScroll: true});
  });
  el('vision-stop').addEventListener('click', () => {
    cancel();
    testedStill = false;
    if (['usb', 'wifi'].includes(source.value)) {
      clearFrame('Camera stopped');
      el('vision-caption').textContent = sourceLabels[source.value];
    } else if (stillImage) draw(stillImage);
    status('Stopped.');
  });
  for (const id of ['vision-port','vision-url']) {
    el(id).addEventListener('input', () => {
      if (id === 'vision-url') cameraAddressEdited = true;
      void prepareStill();
    });
  }
  source.addEventListener('change', () => { void prepareStill(); });
  el('camera-jump').addEventListener('click', async () => {
    if (!isServed || (controller && ['wifi', 'usb'].includes(source.value))) return;
    source.value = 'wifi';
    const preparing = prepareStill();
    const request = revision;
    await preparing;
    if (request !== revision) return;
    if (el('vision-url').value) el('vision-form').requestSubmit();
    else el('vision-url').focus({preventScroll: true});
  });
  el('vision-rotate').addEventListener('click', () => { void prepareStill((photoTurns + 1) % 4, testedStill); });
  el('vision-sample').addEventListener('change', () => { void prepareStill(); });
  el('vision-upload').addEventListener('change', () => { void prepareStill(); });
  function restoreThresholds() {
    let inherited = defaultPercent;
    let saved;
    const valid = n => Number.isInteger(n) && n >= 18 && n <= 100;
    try {
      const legacy = Number(localStorage.getItem(legacyThresholdKey));
      if (valid(legacy)) inherited = legacy;
      saved = JSON.parse(localStorage.getItem(thresholdKey));
    } catch { /* Invalid or unavailable storage falls back to the previous scalar or 38%. */ }
    for (const slider of sliders) {
      const category = slider.dataset.category;
      let percent = saved?.[category];
      if (category === 'Metal' && !valid(percent)) percent = saved?.Can;
      slider.value = valid(percent) ? percent : inherited;
    }
  }

  function applyThresholds(retestPhoto = true) {
    const percentages = Object.fromEntries(sliders.map(slider => [slider.dataset.category, slider.valueAsNumber]));
    if (categoryMinimums && sliders.every(slider => categoryMinimums[slider.dataset.category] === slider.valueAsNumber / 100)) return;
    const initial = !categoryMinimums;
    categoryMinimums = Object.fromEntries(sliders.map(slider => [slider.dataset.category, slider.valueAsNumber / 100]));
    for (const slider of sliders) {
      el('vision-confidence-settings').querySelector('output[for="' + slider.id + '"]').value = slider.value + '%';
      slider.setAttribute('aria-valuetext', slider.value + ' percent');
    }
    const values = Object.values(percentages);
    const low = Math.min(...values);
    const high = Math.max(...values);
    el('vision-confidence-summary').textContent = low === high ? low + '% for all' : low + '–' + high + '%';
    try { localStorage.setItem(thresholdKey, JSON.stringify(percentages)); } catch { /* Applies for this session. */ }
    if (initial) return;
    clearTimeout(retestTimer);
    clearResults();
    if (displayedFrame) draw(displayedFrame);
    if (controller) {
      status('Applying category thresholds…');
    } else if (isServed && still && retestPhoto) {
      status('Analyzing with the new thresholds…');
      retestTimer = setTimeout(() => el('vision-form').requestSubmit(), 180);
    }
  }
  restoreThresholds();
  applyThresholds();
  let saveTimer;
  let saving = false;
  let pendingSave = false;
  window.addEventListener('campus-controller', event => {
    stationPaired = Boolean(event.detail.paired);
    const remote = event.detail.vision_settings;
    if (saving || pendingSave || Date.now() < settingsChangeUntil || !remote ||
      !sliders.every(s => Number.isFinite(remote[s.dataset.category]) && remote[s.dataset.category] >= .18 && remote[s.dataset.category] <= 1)) return;
    if (sliders.every(s => Math.round(remote[s.dataset.category] * 100) === s.valueAsNumber)) return;
    for (const s of sliders) s.value = Math.round(remote[s.dataset.category] * 100);
    applyThresholds(testedStill);
    el('threshold-station-status').textContent = 'Showing the camera station’s saved thresholds.';
  });
  async function saveThresholds() {
    clearTimeout(saveTimer);
    if (!isServed) return;
    pendingSave = true;
    settingsChangeUntil = Date.now() + 6000;
    if (saving) return;
    saving = true;
    const note = el('threshold-station-status');
    while (pendingSave) {
      pendingSave = false;
      const thresholds = categoryMinimums;
      note.textContent = 'Saving station thresholds…';
      try {
        const response = await fetch('/api/hardware/vision-settings',{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({category_confidence:thresholds}),signal:AbortSignal.timeout(5000)});
        if (!response.ok) throw new Error();
        settingsChangeUntil = Date.now() + 1200;
        if (thresholds === categoryMinimums) note.textContent = 'Camera station thresholds saved.';
      } catch {
        settingsChangeUntil = Date.now() + 8000;
        if (thresholds === categoryMinimums) note.textContent = 'Saved in this browser. Use Apply to camera station to retry.';
      }
    }
    saving = false;
  }
  function editThresholds() {
    settingsChangeUntil = Date.now() + 6000;
    applyThresholds();
    clearTimeout(saveTimer);
    saveTimer = setTimeout(saveThresholds,400);
  }
  for (const slider of sliders) slider.addEventListener('input', editThresholds);
  el('threshold-save-station').addEventListener('click', saveThresholds);
  el('threshold-reset').addEventListener('click', () => {
    for (const slider of sliders) slider.value = defaultPercent;
    editThresholds();
  });
  window.addEventListener('pagehide', cancel);
  const params = new URLSearchParams(location.search);
  const linkedSource = params.get('source');
  if (Object.hasOwn(sourceLabels, linkedSource)) source.value = linkedSource;
  const linkedSample = params.get('sample');
  if (source.value === 'sample' && Object.hasOwn(samplePhotos, linkedSample)) el('vision-sample').value = linkedSample;
  void prepareStill();
})();
