/* Isolated Edge/Chromium dashboard integration. All controller and camera requests are intercepted. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');
const site = path.join(__dirname,'../design-preview');
const origin = 'http://127.0.0.1:19978';
const channels = ['Paper','Metal','Plastic','General waste'];
const settings = {
  servos:channels.map(material => ({material,home_us:1000,open_us:1800})),
  levels:channels.map(material => ({material,empty_cm:40,full_cm:5})),
  full_pct:95,gas_delta:300,gas_baseline:null,dht_type:'DHT11',temp_offset:0,rh_offset:0,temp_high:35,rh_high:80
};
const telemetry = {available:{Paper:3,Metal:52,Plastic:null,'General waste':69},distance_cm:[8,24,27.5,27],
  gas_raw:802,gas_state:'Normal',temperature_c:28.2,humidity_pct:52.5};
const device = {mode:'auto',gate:'idle',settings,telemetry};
const snapshot = {paired:false,online:false,age_s:null,status:null,vision_settings:{Paper:.58,Metal:.48,Plastic:.38,'General waste':.38}};
async function main() {
  const browser = await chromium.launch(process.env.EDGE_PATH ? {executablePath:process.env.EDGE_PATH} : {});
  const page = await browser.newPage({viewport:{width:1100,height:800}, reducedMotion:'reduce'});
  const errors = [], posts = [];
  let polls = 0;
  page.on('pageerror',err => errors.push(String(err)));
  await page.route(origin+'/**',async route => {
    const request = route.request(), url = new URL(request.url());
    const reply = (body,status=200) => route.fulfill({status,contentType:'application/json',body:JSON.stringify(body)});
    if (url.pathname === '/api/hardware') { polls++; return reply(snapshot); }
    if (url.pathname.startsWith('/api/hardware/')) {
      const data = request.postDataJSON();
      posts.push({endpoint:url.pathname,...data});
      if (url.pathname.endsWith('/pair')) {
        Object.assign(snapshot,{address:data.address,paired:true,online:true,age_s:1,status:device});
        return reply({ok:true});
      }
      if (url.pathname.endsWith('/vision-settings')) { snapshot.vision_settings=data.category_confidence;return reply({ok:true}); }
      if (url.pathname.endsWith('/reset-background')) return reply({ok:true});
      if (data.op === 'mode') device.mode = data.value;
      if (data.op === 'save_home') settings.servos[data.channel].home_us=data.value;
      if (data.op === 'save_open') settings.servos[data.channel].open_us=data.value;
      if (data.op === 'assign_servo' || data.op === 'assign_level') {
        const targets = data.op === 'assign_servo' ? settings.servos : settings.levels;
        if (data.material && targets.some((x,i) => i!==data.channel && x.material===data.material)) return reply({error:'Material already assigned.'},409);
        targets[data.channel].material=data.material;
      }
      if (data.op === 'capture_empty' || data.op === 'capture_full') {
        settings.levels[data.channel][data.op === 'capture_full' ? 'full_cm' : 'empty_cm']=telemetry.distance_cm[data.channel];
      }
      if (data.op === 'gas_baseline') settings.gas_baseline=telemetry.gas_raw;
      if (data.op === 'settings') for (const k of Object.keys(settings)) if (Object.hasOwn(data,k)) settings[k]=data[k];
      return reply({ok:true});
    }
    if (url.pathname === '/api/wifi-camera') return reply({url:'http://192.168.4.1/capture'});
    const file = path.join(site,url.pathname.slice(1) || 'index.html');
    if (!fs.existsSync(file) || !fs.statSync(file).isFile()) return route.fulfill({status:404,body:''});
    return route.fulfill({path:file});
  });
  const refresh = async () => {
    const received = page.waitForResponse(r => new URL(r.url()).pathname==='/api/hardware');
    await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
    await received;
  };
  const feedback = expected => page.waitForFunction(text => document.getElementById('hardware-feedback').textContent.includes(text) &&
    !document.querySelector('#hardware-pair button').disabled,expected);
  try {
    await page.goto(origin+'/?source=sample');
    await page.waitForFunction(()=>document.getElementById('controller-connection').textContent==='Controller unpaired');
    assert.equal(await page.textContent('#condition-title'),'Unknown');
    assert.match(await page.textContent('#compartments'),/Unknown/);
    await page.waitForFunction(()=>document.getElementById('threshold-paper').value==='58');
    assert.deepEqual(posts,[]);
    await page.getByText('Controller connection',{exact:true}).click();
    await page.fill('#hardware-pair [name=address]','http://192.168.4.20');
    await page.fill('#hardware-pair [name=token]','test-only');
    await page.click('#hardware-pair button');
    await feedback('Controller paired');
    await page.waitForFunction(()=>document.getElementById('controller-connection').textContent==='Controller online');
    assert.equal(await page.inputValue('#hardware-pair [name=token]'),'');
    assert.equal(await page.textContent('#moisture'),'52.5% RH');
    assert.equal(await page.textContent('#air'),'28.2 °C');
    assert.equal(await page.locator('#compartments .space-value strong').first().textContent(),'3%');
    assert.equal(await page.textContent('#condition-title'),'Urgent');
    assert.equal(await page.locator('.marker[data-condition=urgent] .map-pin').first().evaluate(n=>getComputedStyle(n).animationName),'none');
    await page.emulateMedia({reducedMotion:'no-preference'});
    assert.equal(await page.locator('.marker[data-condition=urgent] .map-pin').first().evaluate(n=>getComputedStyle(n).animationName),'urgent-marker');
    assert.equal(await page.locator('#assign-servo-2').isDisabled(),true);
    await page.click('#hardware-toggle-mode');
    await feedback('Calibration mode selected');
    await page.locator('#assign-servo-2').selectOption('Paper');
    await page.getByRole('button',{name:'Save assignment for Gate 3',exact:true}).click();
    await feedback('already assigned');
    await page.locator('#assign-servo-2').selectOption('');
    await page.getByRole('button',{name:'Save assignment for Gate 3',exact:true}).click();
    await feedback('Gate 3 assignment saved');
    await page.locator('#assign-servo-2').selectOption('Plastic');
    await page.getByRole('button',{name:'Save assignment for Gate 3',exact:true}).click();
    await feedback('Gate 3 assignment saved');
    await page.getByRole('button',{name:'Save assignment for US 3',exact:true}).click();
    await feedback('US 3 assignment saved');
    await page.getByText('Gate calibration',{exact:true}).click();
    await page.selectOption('#hardware-gate','2');
    await page.fill('#hardware-pulse','1200');
    for (const [key,msg] of [['preview','Pulse preview'],['home','Home position'],['drop','Drop position'],['test','Gate test']]) {
      if (key==='drop') await page.fill('#hardware-pulse','1950');
      await page.click('[data-action="'+key+'"]');
      await feedback(msg);
    }
    assert.match(await page.textContent('#gate-positions'),/1200 µs.*1950 µs/);
    await page.getByText('Fill sensor calibration',{exact:true}).click();
    await page.selectOption('#hardware-ultrasonic','2');
    await page.click('[data-action=empty]');await feedback('Empty distance captured');
    telemetry.distance_cm[2]=6;
    await page.click('[data-action=full]');await feedback('Full distance captured');
    assert.match(await page.textContent('#sensor-distances'),/Empty 27.5 cm.*Full 6 cm/);
    assert.deepEqual(posts.filter(p=>['capture_empty','capture_full'].includes(p.op)).map(p=>[p.op,p.channel,p.value]),[['capture_empty',2,undefined],['capture_full',2,undefined]]);
    await page.fill('#hardware-full_pct','92');
    await page.click('#hardware-fullness button');await feedback('Full compartment threshold saved');
    assert.equal(settings.full_pct,92);
    await page.getByText('Gas, temperature and humidity',{exact:true}).click();
    await page.click('[data-action=baseline]');await feedback('Gas baseline captured');
    await page.selectOption('#hardware-dht_type','DHT22');
    await page.fill('#hardware-gas_delta','420'); await page.fill('#hardware-temp_offset','2.5');
    await page.fill('#hardware-rh_offset','-3'); await page.fill('#hardware-rh_high','79');
    await refresh();
    assert.equal(await page.inputValue('#hardware-gas_delta'),'420');
    await page.click('#hardware-environment button:not([type])');await feedback('Environment settings saved');
    assert.equal(settings.dht_type,'DHT22');assert.equal(settings.gas_delta,420);assert.equal(settings.temp_offset,2.5);
    assert.equal(settings.rh_offset,-3);assert.equal(settings.rh_high,79);
    await page.click('#hardware-toggle-mode');await feedback('Automatic sorting resumed');
    await page.locator('#threshold-metal').evaluate(n=>{n.value=64;n.dispatchEvent(new Event('input'));});
    await page.waitForFunction(()=>document.getElementById('threshold-station-status').textContent.includes('station thresholds saved.'));
    assert.equal(snapshot.vision_settings.Metal,.64);
    assert.equal(posts.filter(p=>p.op==='preview').length,1);
    assert.equal(posts.filter(p=>p.op==='test').length,1);
    assert.equal(new Set(posts.filter(p=>p.op).map(p=>p.request_id)).size,posts.filter(p=>p.op).length);
    snapshot.age_s=55;
    snapshot.vision_settings.Metal=.77;
    const thresholdWrites = posts.filter(p=>p.endpoint.endsWith('/vision-settings')).length;
    const previous=polls;
    await page.waitForFunction(()=>document.getElementById('moisture').textContent==='Unknown',null,{timeout:7500});
    assert.ok(polls>previous);
    assert.equal(await page.textContent('#condition-title'),'Unknown');
    assert.equal(await page.locator('#hardware-toggle-mode').isDisabled(),true);
    assert.equal(await page.locator('[data-action=preview]').isDisabled(),true);
    assert.equal(await page.inputValue('#threshold-metal'),'77');
    assert.equal(posts.filter(p=>p.endpoint.endsWith('/vision-settings')).length,thresholdWrites);
    snapshot.age_s = 9.65;
    await refresh();
    await page.waitForFunction(()=>document.getElementById('moisture').textContent==='52.5% RH');
    await page.waitForFunction(()=>document.getElementById('moisture').textContent==='Unknown',null,{timeout:1800});
    assert.equal(await page.locator('#bin-list option').count(),20);
    await page.selectOption('#bin-list','12');
    assert.equal(await page.textContent('#condition-title'),'Urgent');
    assert.equal(await page.textContent('#bin-freshness'),'Simulated sensor readings');
    await page.selectOption('#bin-list','0');
    const today = await page.locator('#cleaning-date').getAttribute('max');
    await page.fill('#cleaning-date',today);
    await page.click('#cleaning-form button');
    await page.reload();
    assert.equal(await page.textContent('#record-count'),'1 record');
    assert.equal(await page.locator('#history time').getAttribute('datetime'),today);
    for (const width of [320,390,768]) {
      await page.setViewportSize({width,height:710});
      const layout = await page.evaluate(()=>({page:document.documentElement.scrollWidth,viewport:window.innerWidth,
        spilling:[...document.querySelectorAll('body *')].filter(n=>!n.closest('#map') && n.getBoundingClientRect().right>window.innerWidth)
          .map(n=>n.id||n.className||n.tagName).slice(0,15)}));
      assert.ok(layout.page<=layout.viewport,JSON.stringify(layout));
    }
    assert.deepEqual(errors,[]);
    console.log('Passed controller pairing, assignments, calibration, sensor captures, alert states, live polling, stale values, reduced motion and 19 simulated stations.');
  } finally { await browser.close(); }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
