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
    await p.evaluate(() => { cfg.private = true; });
    await p.waitForTimeout(2000);
    assert.doesNotMatch(await names(), /secret|plan\.js|resume s1/i);
    await p.keyboard.press('j');
    await p.waitForSelector('#journal .nums');
    assert.doesNotMatch(await p.locator('#journal').innerText(), /secret/i);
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
  async 'journal, settings and keys'(p) {
    await p.goto(URL + '?demo&noweather');
    await p.waitForTimeout(500);
    await p.keyboard.press('j');
    await p.waitForSelector('#journal .nums');
    await p.click('[aria-label="The day before"]');
    await p.waitForFunction(() => !document.querySelector('#journal .day').textContent.includes('Today'));
    await p.click('#jWeek');
    await p.waitForSelector('#journal .bars');
    await p.click('[aria-label="The week before"]');
    await p.waitForFunction(() => !document.querySelector('#journal .day').textContent.includes('This week'));
    assert.equal(await p.locator('#journal .weeks .on').count(), 7);
    const [file] = await Promise.all([p.waitForEvent('download'), p.click('#jCard')]);
    assert.match(file.suggestedFilename(), /^claude-office-week-\d{4}-\d\d-\d\d\.png$/);
    await p.click('#journal .bars button:nth-child(3)'); // a day of that week
    await p.waitForFunction(() => document.querySelector('#journal .day').textContent.includes('Wednesday'));
    await p.keyboard.press('s'); // one panel at a time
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
