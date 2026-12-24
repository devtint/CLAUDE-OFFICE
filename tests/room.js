// Tests the room in a real browser. It needs Playwright, and the office must not be running:
//   npm install --no-save playwright && npx playwright install chromium
//   node tests/room.js
// The server gets a made-up home folder, so your own ~/.claude is never read or changed.
const { chromium } = require('playwright');
const { spawn } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net'), assert = require('assert');

const ROOT = path.dirname(__dirname), URL = 'http://127.0.0.1:7788/';
const HOME = fs.mkdtempSync(path.join(os.tmpdir(), 'office-room-'));
const up = () => new Promise(r => { const s = net.connect(7788, '127.0.0.1', () => { s.destroy(); r(true); }); s.on('error', () => r(false)); });

function transcript() { // one session, busy with an edit
  const dir = path.join(HOME, '.claude', 'projects', '-code-secret-app'), at = new Date().toISOString();
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, 's1.jsonl'), [
    { type: 'user', timestamp: at, cwd: '/code/secret-app', message: { content: 'Go' } },
    { type: 'ai-title', aiTitle: 'Secret plans' },
    { type: 'assistant', timestamp: at, message: { model: 'claude-opus-5-6', content: [{ type: 'tool_use', id: 't1', name: 'Edit', input: { file_path: '/code/secret-app/plan.js', old_string: 'a', new_string: 'b' } }] } }
  ].map(x => JSON.stringify(x) + '\n').join(''));
}

const tests = {
  async 'the welcome shows once'(p) {
    await p.goto(URL + '?noweather');
    await p.waitForSelector('#hello.open');
    await p.click('#hGo');
    await p.waitForTimeout(800);
    assert.equal(await p.evaluate(async () => (await (await fetch('/settings')).json()).new), false);
    await p.reload();
    await p.waitForTimeout(1500);
    assert.equal(await p.locator('.panel.open').count(), 0);
  },
  async 'a session comes in, and private mode hides its names'(p) {
    await p.goto(URL + '?noweather');
    await p.waitForFunction(() => agents.length === 1 && agents[0].info.project);
    const names = () => p.evaluate(() => JSON.stringify(agents.map(a => ({ ...a.info, id: '' }))) + // the id is a path, and never shown
       listEl.textContent + document.title);
    assert.match(await names(), /plan\.js/);
    assert.match(await names(), /Secret App: Secret plans/);
    await p.evaluate(() => { cfg.private = true; saveSettings(); });
    await p.waitForTimeout(2000);
    assert.doesNotMatch(await names(), /secret|plan\.js|resume s1/i);
    await p.evaluate(() => { cfg.private = false; saveSettings(); });
    await p.waitForTimeout(600);
  },
  async 'private mode hides the names from the first moment'(p) {
    const save = on => p.evaluate(on => fetch('/settings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ private: on }) }), on);
    await p.goto(URL + '?noweather');
    await save(true);
    await p.route('**/settings', async r => { await new Promise(ok => setTimeout(ok, 500)); await r.continue(); }); // a slow answer
    await p.reload();
    await p.waitForFunction(() => { // looks at every frame until the session is in
      if (/secret|plan\.js/i.test(listEl.textContent + JSON.stringify(agents.map(a => ({ ...a.info, id: '' }))) + JSON.stringify(pops))) window.leaked = true;
      return agents.length === 1;
    });
    assert.equal(await p.evaluate(() => window.leaked), undefined);
    await p.unroute('**/settings');
    await save(false);
  },
  async 'every view, wall, holiday and size draws'(p) {
    await p.goto(URL + '?demo&noweather');
    await p.waitForTimeout(300);
    const drawn = await p.evaluate(() => {
      let n = 0;
      for (const view of VIEWS) for (const kind of Object.keys(WEATHER_LABEL)) { cfg.view = view; weather.kind = kind; draw(now + n++); }
      for (const plant of PLANT_KINDS) for (const claudes of ['claude', 'ghost']) { Object.assign(cfg, { plant, claudes }); draw(now + n++); }
      return n;
    });
    assert.equal(drawn, 7 * 7 + 6);
    for (const [width, height] of [[300, 600], [420, 900], [1280, 720], [2400, 900]]) {
      await p.setViewportSize({ width, height });
      await p.waitForTimeout(100);
      assert.ok(await p.evaluate(() => canvas.getBoundingClientRect().right <= innerWidth + 1), width + ' wide');
    }
    for (const day of ['10-31', '12-31', '02-14']) { await p.goto(URL + '?demo&noweather&hour=21&date=' + day); await p.waitForTimeout(300); }
  },
  async 'settings and keys'(p) {
    await p.goto(URL + '?demo&noweather');
    await p.waitForTimeout(500);
    await p.keyboard.press('s');
    assert.deepEqual(await p.evaluate(() => [...document.querySelectorAll('.panel.open')].map(e => e.id)), ['settings']);
    for (const tab of ['ROOM', 'WINDOW', 'SCREEN', 'OFFICE']) {
      await p.click(`#sTabs button:text-is("${tab}")`);
      assert.equal(await p.locator('#settings .tab.on').getAttribute('data-tab'), tab);
    }
    await p.keyboard.press('Escape');
    assert.equal(await p.locator('.panel.open').count(), 0);
  },
  async 'a postcard is saved'(p) {
    await p.goto(URL + '?demo&noweather');
    await p.waitForTimeout(500);
    const [file] = await Promise.all([p.waitForEvent('download'), p.keyboard.press('p')]);
    assert.match(file.suggestedFilename(), /^claude-office-\d{4}-\d\d-\d\d\.png$/);
    assert.ok(fs.statSync(await file.path()).size > 10000);
    assert.ok(await p.evaluate(() => agents.every(a => a.info.name)), 'the room keeps its names');
  },
  async 'a tapped Claude keeps its card'(p) {
    await p.goto(URL + '?demo&noweather');
    await p.waitForFunction(() => agents.some(a => a.scale > 0.9 && !a.info.parent), null, { timeout: 20000 });
    await p.evaluate(() => pinCard(agents.find(a => a.scale > 0.9 && !a.info.parent), { clientX: 9999, clientY: 9999 }));
    const box = await p.locator('#card.pinned').boundingBox(), size = p.viewportSize();
    assert.ok(box.x >= 0 && box.x + box.width <= size.width && box.y + box.height <= size.height);
    assert.match(await p.locator('#card').innerText(), /RESUME/);
  },
  async 'windows follow each other, and save only what was changed in them'(p) {
    const saved = () => p.evaluate(async () => (await fetch('/settings')).json());
    await p.goto(URL + '?noweather');
    await p.waitForTimeout(500);
    const other = await p.context().browser().newPage();
    await other.goto(URL + '?noweather');
    await other.waitForTimeout(500);
    await other.evaluate(() => { cfg.private = true; saveSettings(); cfg.view = 'forest'; saveSettings(); });
    await p.evaluate(() => { cfg.clock24 = false; saveSettings(); }); // at the same moment
    await p.waitForTimeout(2200);
    let d = await saved();
    assert.deepEqual([d.private, d.view, d.clock24], [true, 'forest', false]);
    assert.deepEqual(await p.evaluate(() => [cfg.private, cfg.view]), [true, 'forest']);
    assert.equal(await other.evaluate(() => cfg.clock24), false);
    await other.close();
    await p.route('**/settings', r => r.fulfill({ status: 500, body: '' })); // no answer at first
    await p.reload();
    await p.waitForTimeout(700);
    assert.equal(await p.evaluate(() => cfg.private), true);
    await p.keyboard.press('m');
    await p.waitForTimeout(700);
    await p.unroute('**/settings');
    await p.waitForTimeout(2500);
    d = await saved();
    assert.deepEqual([d.private, d.view, d.sound], [true, 'forest', true]);
    await p.evaluate(() => { Object.assign(cfg, DEFAULTS); saveSettings(); });
    await p.waitForTimeout(700);
  },
  async 'who needs you always gets a place and one alert'(p) {
    const one = (id, state, parent = '') => ({ id, state, parent, name: 'N' + id, project: 'P', word: state, step: '' });
    let list = [...Array(8)].map((_, i) => one('h' + i, 'working', i > 1 ? 'h0' : ''));
    await p.route('**/state', r => r.fulfill({ json: { claudes: list, ready: true } }));
    await p.goto(URL + '?noweather');
    await p.waitForTimeout(500);
    await p.evaluate(() => { window.told = []; window.Notification = class { constructor(t) { told.push(t); } }; Notification.permission = 'granted'; cfg.alerts = true; });
    await p.waitForTimeout(1000);
    list = [...list, one('w', 'waiting')];
    await p.waitForTimeout(3500);
    assert.ok(await p.evaluate(() => agents.some(a => a.id === 'w')));
    assert.deepEqual(await p.evaluate(() => told), ['Nw needs you']);
  },
  async 'a pinned card follows its Claude'(p) {
    let list = [{ id: 'a', state: 'working', name: 'A', project: 'P', word: 'Working', step: 'one', resume: 'claude --resume a' }];
    await p.route('**/state', r => r.fulfill({ json: { claudes: list, ready: true } }));
    await p.addInitScript(() => Object.defineProperty(window, 'screen', { value: { width: 4000, height: 3000 } })); // not full screen
    await p.setViewportSize({ width: 400, height: 900 });
    await p.goto(URL + '?noweather');
    await p.waitForFunction(() => agents.length);
    await p.locator('.row').focus();
    await p.keyboard.press('Enter');
    assert.match(await p.locator('#card.pinned').innerText(), /one/);
    await p.evaluate(() => { card.querySelector('button').textContent = 'COPIED'; });
    list = [{ ...list[0], state: 'waiting', word: 'May need you', step: 'two' }];
    await p.waitForTimeout(1800);
    assert.match(await p.locator('#card').innerText(), /May need you[^]*two[^]*COPIED/);
    assert.ok(await p.evaluate(() => document.activeElement.classList.contains('row')), 'the row keeps the focus');
    list = [];
    await p.waitForTimeout(1800);
    assert.equal(await p.locator('#card').isVisible(), false);
  },
  async 'the list keeps its height while the screen plays'(p) {
    await p.route('**youtube**', r => r.abort());
    await p.addInitScript(() => Object.defineProperty(window, 'screen', { value: { width: 4000, height: 3000 } })); // not full screen
    await p.setViewportSize({ width: 400, height: 900 });
    await p.goto(URL + '?noweather');
    await p.waitForTimeout(300);
    const heights = await p.evaluate(() => { const h = () => listEl.offsetHeight, all = [h()]; toggleTv(); for (let i = 0; i < 4; i++) { pixelShift(); all.push(h()); } toggleTv(); return [...all, h()]; });
    assert.deepEqual(heights.slice(1), [1, 1, 1, 1].map(() => heights[0] - 200).concat(heights[0]));
  },
  async 'the plant card stays, and the Raspberry Pi is easy to tap'(p) {
    await p.setViewportSize({ width: 300, height: 700 });
    await p.goto(URL + '?demo&noweather');
    await p.waitForTimeout(500);
    const at = (x, y) => p.evaluate(([x, y]) => { const r = canvas.getBoundingClientRect(), k = r.width / W; return [r.left + (x + offsetX()) * k, r.top + y * k]; }, [x, y]);
    await p.evaluate(() => { showPlant({ clientX: 50, clientY: 50 }); });
    await p.mouse.move(120, 60); await p.mouse.move(125, 62);
    assert.ok(await p.locator('#card').isVisible());
    for (const y of [52, 73]) {
      await p.mouse.click(...await at(280, y));
      assert.ok(await p.locator('#settings.open').isVisible(), 'y ' + y);
      await p.keyboard.press('Escape');
    }
  },
  async 'a stopped office says so'(p) {
    await p.goto(URL + '?noweather');
    await p.waitForTimeout(500);
    await p.route('**/state', r => r.abort());
    await p.waitForTimeout(5500);
    assert.match(await p.locator('#stopped').innerText(), /STOPPED/);
    assert.equal(await p.title(), 'Office stopped');
    await p.unroute('**/state');
    await p.waitForTimeout(1800);
    assert.equal(await p.locator('#stopped').isVisible(), false);
    assert.match(await p.title(), /Claude Office/);
  },
  async 'the page alone is a demo'(p) {
    await p.goto('file://' + path.join(ROOT, 'workspace.html') + '?noweather');
    await p.waitForFunction(() => agents.length > 1);
    assert.ok(await p.locator('#try').isVisible());
  }
};

(async () => {
  if (await up()) { console.error('Something already uses port 7788. Stop the office first.'); process.exit(1); }
  transcript();
  const python = process.platform === 'win32' ? 'python' : 'python3';
  const server = spawn(python, ['-B', path.join(ROOT, 'claude-office.py')], { env: { ...process.env, HOME, USERPROFILE: HOME }, stdio: 'inherit' });
  let failed = 0, browser;
  try {
    for (let i = 0; i < 50 && !await up(); i++) await new Promise(r => setTimeout(r, 100));
    browser = await chromium.launch();
    for (const [name, test] of Object.entries(tests)) {
      const p = await browser.newPage({ viewport: { width: 900, height: 700 }, screen: { width: 4000, height: 3000 } });
      p.setDefaultTimeout(10000);
      const errors = [];
      p.on('pageerror', e => errors.push(e.message));
      try { await test(p); assert.deepEqual(errors, []); console.log('ok    ' + name); }
      catch (e) { failed++; console.log('FAIL  ' + name + '\n' + e.stack); }
      await p.close();
    }
  } finally {
    if (browser) await browser.close();
    server.kill();
    await new Promise(r => server.once('exit', r));
    fs.rmSync(HOME, { recursive: true, force: true });
  }
  process.exit(failed ? 1 : 0);
})();
