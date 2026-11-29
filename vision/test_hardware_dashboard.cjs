/* Isolated Edge/Chromium dashboard integration. All controller and camera requests are intercepted. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');
const site = path.join(__dirname,'../design-preview');
const origin = 'http://127.0.0.1:19978';
const channels = ['Paper','Metal','Plastic','General waste'];
const settings = {
  servos:channels.map((material,i) => ({material:i===2 ? null : material,home_us:1000,open_us:1800})),
  levels:channels.map((material,i) => ({material:i===2 ? null : material,empty_cm:40,full_cm:5})),
  full_pct:95,gas_delta:300,gas_baseline:null,dht_type:'DHT11',temp_offset:0,rh_offset:0,temp_high:35,rh_high:80
};
const telemetry = {available:{Paper:3,Metal:52,Plastic:null,'General waste':69},distance_cm:[8,24,27.5,27],
  gas_raw:802,gas_state:'Normal',temperature_c:28.2,humidity_pct:52.5};
const device = {mode:'calibration',gate:'idle',configuration_source:'arduino',mapping_revision:0,actuator_driver_ready:true,settings,telemetry};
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
      if (!['assign_servo','assign_level'].includes(data.op)) return reply({error:'Only assignments can be edited.'},400);
      if (device.gate !== 'idle') return reply({error:'Wait for gate to close.'},409);
      const targets = data.op === 'assign_servo' ? settings.servos : settings.levels;
      const previous = targets[data.channel].material;
      if (data.material) {
        const other = targets.findIndex((c,i) => i !== data.channel && c.material === data.material);
        if (other >= 0) targets[other].material = previous;
      }
      targets[data.channel].material = data.material;
      device.mode = [...settings.servos,...settings.levels].every(c=>c.material) ? 'auto' : 'calibration';
      device.mapping_revision++;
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
    assert.equal(await page.locator('.assignment select').count(),8);
    assert.equal(await page.locator('#hardware-toggle-mode, #hardware [data-action], #hardware-pulse, #hardware-environment').count(),0);
    assert.match(await page.textContent('#hardware-mode'),/6 of 8 assigned/);
    Object.assign(settings.servos[0],{home_deg:92,open_deg:63,angle_source:'confirmed'});
    await refresh();
    await page.waitForFunction(()=>document.querySelector('#servo-assignments').textContent.includes('Saved · Home 92° · Open 63°'));
    assert.match(await page.textContent('#level-assignments'),/Distance 27.5 cm/);
    assert.match(await page.textContent('#hardware-gas-reading'),/802 ADC counts/);

    delete device.configuration_source;
    await refresh();
    await page.waitForFunction(()=>document.querySelector('#hardware-mode').textContent.includes('Upload'));
    assert.ok(await page.locator('#assign-servo-2').isDisabled());
    device.configuration_source='arduino';
    await refresh();
    await page.waitForFunction(()=>!document.querySelector('#assign-servo-2').disabled);
    const assign = async (kind,channel,material) => {
      const label = (kind === 'servo' ? 'Gate ' : 'Sensor ') + (channel+1);
      await page.selectOption('#assign-' + kind + '-' + channel, material);
      const button = page.getByRole('button',{name:'Save assignment for '+label,exact:true});
      const committed = page.waitForResponse(r=>new URL(r.url()).pathname==='/api/hardware/action');
      await button.click();
      assert.ok((await committed).ok());
      await feedback(label+' assignment saved.');
      assert.ok(await button.isDisabled());
    };
    await assign('servo',2,'Plastic');
    assert.match(await page.textContent('#hardware-mode'),/7 of 8 assigned/);
    await assign('level',2,'Plastic');
    assert.match(await page.textContent('#hardware-mode'),/8 of 8 assigned.*Automatic sorting enabled/);

    await assign('servo',2,'Paper');
    assert.equal(await page.inputValue('#assign-servo-0'),'Plastic');
    assert.equal(await page.inputValue('#assign-servo-2'),'Paper');
    assert.equal(await page.inputValue('#assign-level-2'),'Plastic');
    await assign('level',2,'');
    assert.match(await page.textContent('#hardware-mode'),/7 of 8 assigned/);
    await assign('level',2,'Metal');
    assert.equal(await page.inputValue('#assign-level-1'),'');
    await assign('level',1,'Plastic');

    await page.selectOption('#assign-servo-0','General waste');
    await refresh();
    assert.equal(await page.inputValue('#assign-servo-0'),'General waste');
    device.angle_calibration={channel:null,step:'select'};
    await refresh();
    const modeText = page.locator('#hardware-mode');
    await modeText.filter({hasText:'Choose a motor (1–4) in Arduino Serial Monitor'}).waitFor();
    assert.ok(await page.isDisabled('#assign-servo-0'));
    assert.ok(await page.isDisabled('#assign-level-2'));
    device.gate='open';
    await refresh();
    await modeText.filter({hasText:'after the gate returns home'}).waitFor();
    device.gate='idle';
    for (const step of ['home','open']) {
      device.angle_calibration={channel:1,step};
      await refresh();
      await modeText.filter({hasText:'Gate 2 · setting the '+step+' angle in Arduino Serial Monitor'}).waitFor();
      assert.ok(await page.isDisabled('#assign-servo-0'));
    }
    device.angle_calibration=null;
    device.gate_test_menu=true;
    await refresh();
    await page.waitForFunction(()=>document.getElementById('hardware-mode').textContent.includes('Motor test'));
    assert.equal(await page.isDisabled('#assign-servo-0'),true);
    device.gate_test_menu=false;
    device.gate='open';
    await refresh();
    await page.waitForFunction(()=>document.querySelector('#assign-servo-0').disabled);
    assert.match(await page.textContent('#hardware-mode'),/idle/);
    device.gate='idle';
    await refresh();
    await page.waitForFunction(()=>!document.querySelector('#assign-servo-0').disabled);
    await page.selectOption('#assign-servo-0','Plastic');
    assert.ok(await page.getByRole('button',{name:'Save assignment for Gate 1',exact:true}).isDisabled());
    await page.locator('#threshold-metal').evaluate(n=>{n.value=64;n.dispatchEvent(new Event('input'));});
    await page.waitForFunction(()=>document.getElementById('threshold-station-status').textContent.includes('station thresholds saved.'));
    assert.equal(snapshot.vision_settings.Metal,.64);
    assert.deepEqual([...new Set(posts.filter(p=>p.op).map(p=>p.op))].sort(),['assign_level','assign_servo']);
    assert.equal(new Set(posts.filter(p=>p.op).map(p=>p.request_id)).size,posts.filter(p=>p.op).length);
    snapshot.age_s=55;
    snapshot.vision_settings.Metal=.77;
    const thresholdWrites = posts.filter(p=>p.endpoint.endsWith('/vision-settings')).length;
    const previous=polls;
    await page.waitForFunction(()=>document.getElementById('moisture').textContent==='Unknown',null,{timeout:7500});
    assert.ok(polls>previous);
    assert.equal(await page.textContent('#condition-title'),'Unknown');
    assert.ok(await page.locator('#assign-servo-0').isDisabled());
    assert.match(await page.textContent('#level-assignments'),/Distance unknown/);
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
    console.log('Passed pairing, material assignments and swaps, readiness, read-only sensors, stale telemetry, live alerts and the 19 simulated stations.');
  } finally { await browser.close(); }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
