/* Regression exercise for the live dashboard. Runs in isolated Chromium pages with camera and serial I/O simulated. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const root = path.resolve(__dirname, '../design-preview');
const testOrigin = 'http://127.0.0.1:19979';
const pairedA = 'http://192.168.4.1/capture';
const pairedB = 'http://192.168.4.2/capture';
const manual = 'http://192.168.4.50/custom';
const image = 'data:image/jpeg;base64,' + fs.readFileSync(path.join(root, 'test-photos/plastic-bottle.jpg')).toString('base64');
const thresholdKey = 'campus-waste.vision.category-confidence-percentages';

async function createFixture(browser, source, steps, savedThresholds) {
  const page = await browser.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.route(testOrigin + '/**', async route => {
    const url = new URL(route.request().url());
    const file = path.join(root, url.pathname.slice(1) || 'index.html');
    if (!fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({path: file});
  });
  await page.addInitScript(({image, steps, pairedA, savedThresholds, thresholdKey}) => {
    if (savedThresholds && localStorage.getItem(thresholdKey) === null) {
      localStorage.setItem(thresholdKey, JSON.stringify(savedThresholds));
    }
    const nativeFetch = window.fetch.bind(window);
    window.cam = {steps, calls: [], pairs: 0, paired: pairedA, aborted: 0, release: {}, hardwarePosts: []};
    const fillText = CanvasRenderingContext2D.prototype.fillText;
    CanvasRenderingContext2D.prototype.fillText = function(label, ...args) {
      if (this.canvas.id === 'vision-canvas') window.cam.overlay = label;
      return fillText.call(this, label, ...args);
    };
    const untilAbort = signal => new Promise((_,reject) => {
      signal.addEventListener('abort', () => { window.cam.aborted++; reject(signal.reason); }, {once:true});
    });
    window.fetch = async (url, options = {}) => {
      if (url === '/api/hardware') return Response.json({paired:!!window.cam.station,online:false,age_s:null,status:null});
      if (String(url).startsWith('/api/hardware/')) {
        window.cam.hardwarePosts.push({url,payload:JSON.parse(options.body)});
        return Response.json({ok:true});
      }
      if (url === '/api/wifi-camera') {
        window.cam.pairs++;
        return Response.json({url:window.cam.paired});
      }
      if (url !== '/api/camera' && url !== '/api/usb' && url !== '/api/detect') return nativeFetch(url, options);
      const s = window.cam;
      let step = s.steps.shift() || 'hang';
      if (s.periodic) {
        await new Promise(resolve=>setTimeout(resolve,250));
        options.signal.throwIfAborted();
        const windowNumber = Math.floor((performance.now()-s.since)/10000);
        step = windowNumber>s.drops ? '503' : 'good';
        if (step==='503') s.drops++;
      }
      s.calls.push({url, setting:url==='/api/detect' ? null : JSON.parse(options.body), step});
      if (s.screens) {
        const value = id => document.getElementById(id).textContent;
        s.screens.push([value('detected'),value('route'),value('confidence')]);
      }
      if (step.startsWith('defer-')) {
        await new Promise(resolve => { s.release[step] = resolve; });
        step = step.slice(6);
      }
      if (step === 'hang') return untilAbort(options.signal);
      if (step === 'disconnect') throw new TypeError('Failed to fetch');
      if (step === '503') return Response.json({error:'Camera busy.'},{status:503});
      if (step === 'lease-changed') return Response.json({error:'Use the camera address paired on the laptop.'},{status:403});
      if (step === 'forbidden') return Response.json({error:'Open the local dashboard.'},{status:403});
      if (step === 'usb400') return Response.json({error:'Cannot read COM5. Check USB, then close any open Serial Monitor.'},{status:400});
      if (step === '429') return Response.json({error:'Busy'},{status:429});
      if (step === 'truncated') return new Response('{"image":',{headers:{'Content-Type':'application/json'}});
      if (step === 'incomplete') return Response.json({image});
      if (step === 'invalid') return Response.json({error:'Use the camera’s numeric Wi-Fi IP address.'},{status:400});
      const category_confidence = JSON.parse(options.headers['X-Category-Confidence']);
      s.lastThresholds = category_confidence;
      const detections = [{category:'Plastic',confidence:0.92,box:[0.1,0.1,0.8,0.9]}];
      if (step.startsWith('decision-')) {
        let sorting = {phase:'confirmed',material:'Plastic',destination:'Plastic',remaining_ms:0,actuated:true,message:'Plastic confirmed.'};
        if (step.startsWith('decision-checking')) {
          detections[0].category = step.endsWith('metal') ? 'Metal' : 'Plastic';
          sorting = {phase:'checking',material:null,destination:null,remaining_ms:step.endsWith('metal') ? 4000 : 900,actuated:false};
        } else if (step.endsWith('overflow')) Object.assign(sorting,{destination:'General waste',message:'Plastic compartment full.'});
        else if (step.includes('preview-')) {
          const phase = step.endsWith('-checking') ? 'checking' : step.endsWith('-empty') ? 'ready' : 'confirmed';
          const preview_reason = step.includes('assignments') ? 'assignment_setup' :
            step.includes('calibration') ? 'calibration' : 'controller_offline';
          if (step.endsWith('fallback')) Object.assign(detections[0],{category:'General waste',confidence:.20,routing_reason:'ambiguous'});
          if (phase === 'ready') detections.length = 0;
          sorting = {phase,preview:true,preview_reason,material:phase==='confirmed' ? detections[0].category : null,
            destination:null,actuated:false,remaining_ms:phase==='checking' ? 3200 : 0,message:'Preview decision.'};
        }
        else if (step.endsWith('held')) Object.assign(sorting,{phase:'blocked',destination:null,actuated:false,message:'Both compartments are full.'});
        else if (step.endsWith('offline')) Object.assign(sorting,{phase:'blocked',destination:null,actuated:false,message:'Controller offline.'});
        else if (step.endsWith('latched-unmatched')) detections.length = 0;
        const activeLimits = step.endsWith('station-limits') ? {...category_confidence,Metal:.79} : category_confidence;
        return Response.json({image, elapsed_ms:12,category_confidence:activeLimits,detections,status:detections.length?'single':'none',
          live_scene:detections.length || step.includes('unmatched')?'foreground':'ready',sorting});
      }
      if (step==='unmatched') return Response.json({image,elapsed_ms:12,category_confidence,detections:[],status:'none',live_scene:'foreground'});
      if (['calibrating','recalibrating','ready','foreground'].includes(step)) {
        // Deliberately leave a box on calibration frames to detect stale rendering.
        return Response.json({image,elapsed_ms:12,category_confidence,detections,status:'single',
          live_scene:step === 'recalibrating' ? step : {state:step}});
      }
      if (step === 'empty' || step === 'legacy-empty') {
        const empty = {image,elapsed_ms:12,category_confidence,detections:[],status:'none'};
        if (step === 'legacy-empty') empty.frame_fallback={category:'General waste',routing_reason:'no_detection'};
        return Response.json(empty);
      }
      if (step === 'ambiguous' || step === 'below_threshold') {
        Object.assign(detections[0],{category:'General waste',confidence:0.21,routing_reason:step,
          model_category:'Plastic',model_confidence:0.21});
      }
      if (step === 'food') {
        Object.assign(detections[0],{category:'General waste',matched_prompt:'banana peel',routing_reason:'classified'});
      }
      const materialExamples = {
        'metal-lid': ['Metal', 'loose metal lid'],
        'plastic-can': ['Plastic', 'plastic-bodied can with a metal lid'],
        'plastic-sheet': ['Plastic', 'transparent plastic screen protector']
      };
      if (materialExamples[step]) {
        const [category, matched_prompt] = materialExamples[step];
        Object.assign(detections[0], {category, matched_prompt, routing_reason:'classified'});
      }
      if (step === 'multiple') return Response.json({image,elapsed_ms:12,category_confidence,detections:[...detections,...detections],status:'multiple'});
      return Response.json({image:step==='corrupt'?'data:image/jpeg;base64,AAAA':image,
        elapsed_ms:12, category_confidence, detections,status:'single'});
    };
  },{image,steps,pairedA,savedThresholds,thresholdKey});
  await page.goto(testOrigin + '/?source=' + source + '#sorting');
  if(source === 'wifi') await page.waitForFunction(() => document.getElementById('vision-url').value.includes('/capture'));
  return {page, errors, run:()=>page.click('#vision-run'), stop:()=>page.click('#vision-stop')};
}

async function canvasIsUnmarked(page) {
  return page.evaluate(async src => {
    const img = new Image();
    img.src = src;
    await img.decode();
    const actual = document.getElementById('vision-canvas'), reference = document.createElement('canvas');
    reference.width = actual.width;
    reference.height = actual.height;
    reference.getContext('2d').drawImage(img, 0, 0, reference.width, reference.height);
    return !actual.hidden && actual.toDataURL() === reference.toDataURL();
  }, image);
}

(async () => {
  const browser = await chromium.launch(process.env.EDGE_PATH ? {executablePath:process.env.EDGE_PATH} : {});
  try {
    await Promise.all([
      ...['unmatched','decision-preview-unmatched-empty','decision-latched-unmatched'].map(async step=>{
        const {page,errors,run,stop}=await createFixture(browser,'wifi',[step,'hang']);
        await run();await page.waitForFunction(()=>window.cam.calls.at(-1)?.step==='hang');
        assert.equal(await page.textContent('#detected'),'No item detected');
        assert.equal(await page.textContent('#vision-scene'),'Change in view · looking for an item');
        assert.equal(await page.textContent('#route'),'—');
        assert.equal(await canvasIsUnmarked(page),true);
        await stop();assert.deepEqual(errors,[]);await page.close();
        console.log(step+' distinguishes movement from a recognized waste item.');
      }),
      (async () => {
        const {page,errors,run,stop}=await createFixture(browser,'wifi',['defer-decision-confirmed','defer-decision-preview-offline','hang']);
        await run();
        await page.waitForFunction(()=>Boolean(window.cam.release['defer-decision-confirmed']));
        await page.evaluate(()=>{
          const raf=window.requestAnimationFrame.bind(window);
          window.requestAnimationFrame=paint=>{
            window.requestAnimationFrame=raf;
            window.cam.resumePaint=()=>raf(paint);
            return 0;
          };
          window.cam.release['defer-decision-confirmed']();
        });
        await page.waitForFunction(()=>Boolean(window.cam.resumePaint),null,{polling:50});
        await page.waitForTimeout(2600);
        await page.evaluate(()=>window.cam.resumePaint());
        await page.waitForFunction(()=>Boolean(window.cam.release['defer-decision-preview-offline']));
        assert.equal(await page.textContent('#detected'),'—');
        assert.equal(await page.textContent('#route'),'—');
        assert.equal(await page.locator('#vision-disposition-row').isVisible(),false);
        assert.equal(await page.locator('#vision-scene-row').isVisible(),false);
        await page.evaluate(()=>window.cam.release['defer-decision-preview-offline']());
        await page.waitForFunction(()=>window.cam.calls.at(-1)?.step==='hang');
        assert.equal(await page.textContent('#detected'),'Plastic');
        await stop();assert.deepEqual(errors,[]);await page.close();
        console.log('After a suspended paint, the dashboard discards the old gate result and renders the next fresh detection.');
      })(),
      (async () => {
        const {page,errors,stop} = await createFixture(browser,'sample',['decision-preview-offline','hang']);
        await page.click('#camera-jump');
        await page.waitForFunction(()=>window.cam.calls.at(-1)?.step==='hang',null,{timeout:8000});
        assert.equal(await page.inputValue('#vision-source'),'wifi');
        assert.equal(await page.textContent('#detected'),'Plastic');
        assert.match(await page.textContent('#vision-disposition'),/gates paused.*offline/i);
        assert.deepEqual(await page.evaluate(()=>window.cam.hardwarePosts),[]);
        await stop();assert.deepEqual(errors,[]);await page.close();
        console.log('Open camera switches from the reference photo and starts the paired Wi-Fi feed.');
      })(),
      (async () => {
        const steps=['defer-decision-preview-offline-checking','defer-decision-preview-offline','defer-decision-preview-calibration-fallback','defer-decision-preview-offline-empty','defer-decision-preview-assignments','hang'];
        const {page,errors,run,stop}=await createFixture(browser,'wifi',steps);
        await run();
        for (let i=0;i<steps.length-1;i++) {
          await page.waitForFunction(k=>Boolean(window.cam.release[k]),steps[i]);
          await page.evaluate(k=>window.cam.release[k](),steps[i]);
          await page.waitForFunction(k=>window.cam.calls.at(-1)?.step===k,steps[i+1]);
          const [label,confidence] = [['Checking item','—'],['Plastic','92%'],['General waste','Fallback'],['No item detected','—'],['Plastic','92%']][i];
          assert.equal(await page.textContent('#detected'),label);
          assert.equal(await page.textContent('#confidence'),confidence);
          assert.equal(await page.textContent('#route'),'—');
          assert.equal(await canvasIsUnmarked(page),i===3);
          const gateMessage = [/offline/i, /offline/i, /calibration/i, /offline/i, /assign compartments/i][i];
          assert.match(await page.textContent('#vision-disposition'),gateMessage);
          if(i===0) {
            assert.match(await page.textContent('#vision-status'),/4 s/);
            assert.equal(await page.evaluate(()=>window.cam.overlay),'Checking item');
          }
        }
        assert.deepEqual(await page.evaluate(()=>window.cam.hardwarePosts),[]);
        await stop();assert.deepEqual(errors,[]);await page.close();
        console.log('Camera-only decisions show confirmed materials, preserve the empty scene and fallback, and leave gate routing unset.');
      })(),
      (async () => {
        const {page,errors,run,stop}=await createFixture(browser,'wifi',['defer-lease-changed','decision-confirmed','hang']);
        await run();
        await page.waitForFunction(()=>Boolean(window.cam.release['defer-lease-changed']));
        await page.evaluate(url=>{window.cam.paired=url;window.cam.release['defer-lease-changed']();},pairedB);
        await page.waitForFunction(()=>window.cam.calls.at(-1)?.step==='hang',null,{timeout:8000});
        assert.equal(await page.inputValue('#vision-url'),pairedB);
        assert.equal(await page.evaluate(()=>window.cam.calls.at(-1).setting.url),pairedB);
        await stop();
        await page.evaluate(()=>window.cam.steps=['forbidden']);
        await run();
        await page.waitForFunction(()=>document.getElementById('vision-status').textContent.includes('Open the local dashboard.'));
        assert.equal(await page.locator('#vision-stop').isVisible(),false);
        await page.fill('#vision-url',manual);
        await page.evaluate(()=>window.cam.steps=['lease-changed']);
        await run();
        await page.waitForFunction(()=>document.getElementById('vision-status').textContent.includes('paired on the laptop'));
        assert.equal(await page.locator('#vision-stop').isVisible(),false);
        assert.equal(await page.inputValue('#vision-url'),manual);
        assert.deepEqual(errors,[]);await page.close();
        console.log('Automatically paired Wi-Fi recovers a changed lease; forbidden requests and pinned invalid addresses stop.');
      })(),
      (async () => {
        const {page,errors,run,stop}=await createFixture(browser,'wifi',['decision-station-limits','hang']);
        await run();
        await page.waitForFunction(()=>document.getElementById('route').textContent==='Plastic');
        assert.match(await page.textContent('#threshold-station-status'), /station’s saved thresholds/);
        assert.equal(await page.locator('#vision-canvas').isVisible(),true);
        await stop();assert.deepEqual(errors,[]);await page.close();
        console.log('A paired camera frame with another operator’s active thresholds remains visible and shows the authoritative decision.');
      })(),
      ...['sample','usb','wifi'].map(async source => {
        const {page,errors,run,stop}=await createFixture(browser,source,['decision-confirmed','hang']);
        if (source==='wifi') await page.evaluate(()=>{
          window.cam.station=true;
          window.dispatchEvent(new CustomEvent('campus-controller',{detail:{paired:true,online:false,age_s:null}}));
        });
        await run();await page.waitForFunction(()=>document.getElementById('route').textContent==='Plastic');
        if (source==='wifi') {
          await page.click('#vision-reset-background');
          await page.waitForFunction(()=>window.cam.hardwarePosts.length===1);
          assert.deepEqual(await page.evaluate(()=>window.cam.hardwarePosts),[{url:'/api/hardware/reset-background',payload:{}}]);
        } else {
          assert.deepEqual(await page.evaluate(()=>window.cam.hardwarePosts),[]);
          if (source==='usb') assert.equal(await page.textContent('#vision-disposition'),'Preview only');
          else assert.equal(await page.locator('#vision-disposition-row').isVisible(),false);
        }
        if (source!=='sample') await stop();
        assert.deepEqual(errors,[]);await page.close();
        console.log(source+' preview or shared background follows the intended controller path.');
      }),
      (async () => {
        const outcomes = ['checking-metal','checking-plastic','confirmed','overflow','held','offline'];
        const steps = outcomes.map(name => 'defer-decision-' + name);
        const {page,errors,run,stop} = await createFixture(browser,'wifi',[...steps,'hang']);
        await run();
        for (const [i,outcome] of outcomes.entries()) {
          await page.waitForFunction(k => window.cam.calls.at(-1)?.step === k, steps[i]);
          await page.evaluate(k => window.cam.release[k](),steps[i]);
          await page.waitForFunction(k => window.cam.calls.at(-1)?.step === k,steps[i+1] || 'hang');
          if (outcome.startsWith('checking')) {
            assert.equal(await page.textContent('#detected'),'Checking item');
            assert.equal(await page.textContent('#route'),'—');
            assert.equal(await page.textContent('#confidence'),'—');
            assert.equal(await canvasIsUnmarked(page),false);
            assert.equal(await page.evaluate(()=>window.cam.overlay),'Checking item');
            assert.match(await page.textContent('#vision-status'),outcome.endsWith('metal') ? /4 s/ : /1 s/);
          } else {
            assert.equal(await page.textContent('#detected'),'Plastic');
            assert.equal(await page.textContent('#route'),outcome === 'confirmed' ? 'Plastic' : outcome === 'overflow' ? 'General waste' : '—');
            if (outcome === 'overflow') assert.match(await page.textContent('#vision-status'),/Overflow/);
            if (outcome === 'held' || outcome === 'offline') assert.equal(await page.textContent('#vision-disposition'),'Held');
            if (outcome === 'offline') assert.match(await page.textContent('#vision-status'),/offline/);
          }
        }
        await stop();
        assert.deepEqual(errors,[]);
        await page.close();
        console.log('Four-second checking tracks one item with a neutral outline; only the confirmed material can identify the box or a destination.');
      })(),
      ...['wifi','usb'].map(async source => {
        const steps = ['defer-calibrating','defer-ready','defer-foreground','503','foreground','foreground','foreground',
          'defer-stale','defer-recalibrating','defer-ready','hang'];
        const {page,errors,run,stop} = await createFixture(browser, source, steps);
        const waitStep = step => page.waitForFunction(key => window.cam.calls.at(-1)?.step === key, step);
        const release = step => page.evaluate(key => window.cam.release[key](), step);
        const waitForSession = () => page.evaluate(() => window.cam.calls.at(-1).setting.scene_session);
        if (source === 'wifi') await page.evaluate(() => Object.defineProperty(crypto,'randomUUID',{value:undefined}));
        assert.equal(await page.locator('#vision-reset-background').isVisible(), false);
        await run();
        await waitStep('defer-calibrating');
        const first = await waitForSession();
        assert.match(first, /^[a-zA-Z0-9-]+$/);
        assert.match(await page.textContent('#vision-scene'), /keep the area clear briefly/);
        await release('defer-calibrating');
        await waitStep('defer-ready');
        assert.equal(await page.textContent('#detected'), 'Learning background');
        assert.equal(await page.textContent('#route'), '—');
        assert.equal(await canvasIsUnmarked(page), true);
        await release('defer-ready');
        await waitStep('defer-foreground');
        assert.equal(await page.textContent('#vision-scene'), 'Ready for an item');
        assert.equal(await page.textContent('#detected'), 'No item detected');
        await page.locator('#threshold-metal').evaluate(node => { node.value = 54; node.dispatchEvent(new Event('input')); });
        await release('defer-foreground');
        await waitStep('defer-stale');
        assert.equal(await page.textContent('#vision-scene'), 'Item in view');
        assert.equal(await page.textContent('#route'), 'Plastic');
        assert.equal(await canvasIsUnmarked(page), false);
        assert.equal(await page.evaluate(id => window.cam.calls.every(c => c.setting.scene_session === id), first), true);
        assert.equal(await page.evaluate(() => window.cam.lastThresholds.Metal), 0.54);
        await page.click('#vision-reset-background');
        await waitStep('defer-recalibrating');
        const second = await waitForSession();
        assert.notEqual(second, first);
        await release('defer-stale');
        await page.waitForTimeout(100);
        assert.equal(await page.textContent('#route'), '—');
        assert.match(await page.textContent('#vision-scene'), /^Learning background/);
        assert.equal(await canvasIsUnmarked(page), true);
        await release('defer-recalibrating');
        await waitStep('defer-ready');
        assert.match(await page.textContent('#vision-scene'), /^Relearning background/);
        assert.equal(await canvasIsUnmarked(page), true);
        await release('defer-ready');
        await waitStep('hang');
        assert.equal(await waitForSession(), second);
        assert.equal(await page.textContent('#vision-scene'), 'Ready for an item');
        await stop();
        assert.equal(await page.locator('#vision-scene-row').isVisible(), false);
        assert.equal(await page.locator('#vision-reset-background').isVisible(), false);
        const count = await page.evaluate(() => window.cam.calls.length);
        await run();
        await page.waitForFunction(n => window.cam.calls.length > n, count);
        assert.notEqual(await waitForSession(), second);
        await stop();
        assert.deepEqual(errors, []);
        await page.close();
        console.log(source + ' session survives retry and threshold edits; reset ignores delayed frames and calibration preserves the unmarked image.');
      }),
      ...[ [ {Can:73}, 73 ], [ {Can:84, Metal:67}, 67 ] ].map(async ([oldSettings, expectedMetal]) => {
        const otherMaterials = {Paper:52, Plastic:45, 'General waste':36};
        const {page,errors,run} = await createFixture(browser, 'sample', ['metal-lid','plastic-can','plastic-sheet'], {...otherMaterials,...oldSettings});
        const expected = {...otherMaterials, Metal:expectedMetal};
        for (let load = 0; load < 2; load++) {
          if (load) await page.reload();
          assert.equal(await page.inputValue('#threshold-metal'), String(expectedMetal));
          assert.deepEqual(await page.evaluate(key => JSON.parse(localStorage.getItem(key)), thresholdKey), expected);
        }
        assert.deepEqual(await page.locator('#compartments h4').allTextContents(), ['Paper','Metal','Plastic','General waste']);
        assert.equal(await page.locator('#vision-reset-background').isVisible(), false);
        assert.equal(await page.locator('#vision-scene-row').isVisible(), false);
        assert.equal(await page.locator('[aria-label="Metal compartment available space"]').count(), 1);
        assert.equal(await page.locator('#vision-sample option[value="can"]').textContent(), 'Drink can');
        for (const [item, bin] of [
          ['Loose metal lid','Metal'], ['Plastic-bodied can with a metal lid','Plastic'], ['Transparent plastic screen protector','Plastic']
        ]) {
          await run();
          await page.waitForFunction(expected => document.getElementById('detected').textContent === expected, item);
          assert.equal(await page.textContent('#route'), bin);
          assert.equal(await page.textContent('#confidence'), '92%');
        }
        assert.deepEqual(await page.evaluate(()=>window.cam.lastThresholds), {Paper:.52,Metal:expectedMetal/100,Plastic:.45,'General waste':.36});
        assert.deepEqual(errors,[]);
        await page.close();
        console.log(`Canonical Metal threshold survived reload at ${expectedMetal}%; Metal and Plastic results routed correctly.`);
      }),
      (async () => {
        const {page,errors,run,stop}=await createFixture(browser,'usb',['ambiguous','below_threshold','ambiguous','legacy-empty','good','good','good','multiple','empty','hang']);
        await page.evaluate(()=>{window.cam.screens=[];});
        await run();
        await page.waitForFunction(()=>window.cam.calls.at(-1)?.step==='hang');
        const screens=await page.evaluate(()=>window.cam.screens);
        const empty=['No item detected','—','—'];
        assert.deepEqual(screens[1],['General waste','—','Fallback']);
        assert.deepEqual(screens[2],['General waste','—','Fallback']);
        assert.deepEqual(screens[3],['General waste','General waste','Fallback']);
        assert.deepEqual(screens[4],empty);
        assert.deepEqual(screens[9],empty);
        assert.deepEqual(screens.slice(5,8).map(s=>s[1]),['—','—','Plastic']);
        assert.deepEqual(screens[8],['Multiple items','—','—']);
        await stop();assert.equal(await page.textContent('#route'),'—');
        assert.deepEqual(errors,[]);await page.close();
        console.log('Localized uncertain items route after three frames; empty frames clear routing and restart stability.');
      })(),
      (async () => {
        const {page,errors,run}=await createFixture(browser,'sample',['below_threshold','legacy-empty','food','empty']);
        assert.equal(await page.textContent('#route'),'—');
        await run();await page.waitForFunction(()=>document.getElementById('confidence').textContent==='Fallback');
        assert.equal(await page.textContent('#route'),'General waste');
        await run();await page.waitForFunction(()=>document.getElementById('detected').textContent==='No item detected');
        assert.equal(await page.textContent('#route'),'—');
        assert.equal(await page.textContent('#confidence'),'—');
        assert.equal(await canvasIsUnmarked(page),true);
        await run();await page.waitForFunction(()=>document.getElementById('detected').textContent==='Banana peel');
        assert.equal(await page.textContent('#route'),'General waste');
        assert.equal(await page.textContent('#confidence'),'92%');
        await run();await page.waitForFunction(()=>document.getElementById('detected').textContent==='No item detected');
        assert.equal(await page.textContent('#route'),'—');
        assert.equal(await page.textContent('#confidence'),'—');
        assert.deepEqual(errors,[]);await page.close();
        console.log('Empty photos clear the previous box and suggestion; recognized food and uncertain items have distinct confidence states.');
      })(),
      (async () => {
        const {page,errors,run,stop} = await createFixture(browser,'wifi',['good','good','good','503','503','503','disconnect','corrupt','truncated','incomplete','429','good','good','good','hang']);
        await run();
        await page.waitForFunction(() => window.cam.calls.some(c => c.step==='503') && document.getElementById('route').textContent==='—');
        assert.equal(await page.textContent('#vision-fps'),'—');
        assert.equal(await page.locator('#vision-canvas').isVisible(),true);
        await page.evaluate(p=>window.cam.paired=p,pairedB);
        await page.waitForFunction(() => window.cam.calls.at(-1)?.step==='hang' && document.getElementById('route').textContent==='Plastic',null,{timeout:25000});
        assert.equal(await page.inputValue('#vision-url'),pairedB);
        assert.equal(await page.evaluate(()=>window.cam.calls.at(-1).setting.url),pairedB);
        await stop();
        const count=await page.evaluate(()=>window.cam.calls.length);
        await page.waitForTimeout(800);
        assert.equal(await page.evaluate(()=>window.cam.calls.length),count);
        assert.equal(await page.textContent('#vision-status'),'Stopped.');
        assert.equal(await page.evaluate(()=>window.cam.aborted),1);
        assert.deepEqual(errors,[]); await page.close();
        console.log('Wi-Fi recovered after sustained, network, decode and busy failures; updated pairing and Stop verified.');
      })(),
      (async () => {
        const {page,errors,run,stop}=await createFixture(browser,'usb',[]);
        await page.evaluate(()=>Object.assign(window.cam,{periodic:true,since:performance.now(),drops:0}));
        await run();
        await page.waitForFunction(()=>window.cam.drops===2 && window.cam.calls.at(-1)?.step==='good' && document.getElementById('route').textContent==='Plastic',null,{timeout:30000});
        await stop();
        assert.deepEqual(errors,[]); await page.close();
        console.log('Live camera remained active across two separate outages ten seconds apart and rebuilt three-frame agreement each time.');
      })(),
      (async () => {
        const {page,errors,run,stop} = await createFixture(browser,'wifi',['503','good','good','good','hang']);
        await page.fill('#vision-url',manual);
        await page.evaluate(p=>window.cam.paired=p,pairedB);
        await run();
        await page.waitForFunction(()=>document.getElementById('route').textContent==='Plastic');
        assert.equal(await page.evaluate(m=>window.cam.calls.every(c=>c.setting.url===m),manual),true);
        await stop();
        await page.evaluate(()=>window.cam.steps=['invalid']);
        await run();await page.waitForFunction(()=>document.getElementById('vision-status').textContent.includes('numeric'));
        assert.equal(await page.locator('#vision-stop').isVisible(),false);
        assert.equal(await page.textContent('#route'),'—');
        assert.equal(await page.textContent('#confidence'),'—');
        assert.deepEqual(errors,[]); await page.close();
        console.log('Manual address persisted through reconnect, and invalid configuration stopped with its specific error.');
      })(),
      (async () => {
        const {page,errors,run,stop}=await createFixture(browser,'usb',['good','good','good','hang','usb400','503','good','good','good','503']);
        await run();
        await page.waitForFunction(()=>document.getElementById('route').textContent==='Plastic');
        await page.waitForFunction(()=>document.getElementById('vision-caption').textContent.includes('Last received'));
        assert.equal(await page.textContent('#route'),'—');
        assert.equal(await page.textContent('#vision-fps'),'—');
        await page.waitForFunction(()=>window.cam.aborted===1 && window.cam.calls.at(-1)?.step==='503' && window.cam.calls.length===10,null,{timeout:30000});
        assert.equal(await page.evaluate(()=>window.cam.calls.every(c=>c.url==='/api/usb' && c.setting.port==='COM5')),true);
        await stop();const count=await page.evaluate(()=>window.cam.calls.length);
        await page.waitForTimeout(1000);
        assert.equal(await page.evaluate(()=>window.cam.calls.length),count);
        assert.deepEqual(errors,[]); await page.close();
        console.log('USB deadline recovered; stalled frame cleared, legacy USB failure and 503 retried, Stop canceled the backoff.');
      })()
    ]);
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;});
