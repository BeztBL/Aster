// Optional: node tests/desktop_smoke.cjs with Playwright and Chromium (or CHROME_PATH).
// Exercise the loopback routes, response headers and browser bridge using a
// temporary profile, synthetic usage and a stubbed OS window launcher.
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const path = require('node:path');
const readline = require('node:readline');
const { chromium } = require('playwright');

const server = `
import os, sys, tempfile, threading
from pathlib import Path
from datetime import datetime, timezone

def usage(include_explorer=False, total_from="", **kwargs):
    now = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc).timestamp()
    current = dict(totalTokens=100, actualUSD=1, steps=1)
    total = current if total_from else dict(totalTokens=150, actualUSD=2, steps=2)
    scope = dict(ranges={"today": current, "7d": current, "month": total, "all": total})
    result = dict(asOf=now, privacyMode=False, totalFrom=total_from, updatedAt="10:00:00",
                  scopes=dict(all=scope, gemini=scope), codexAccounts=[])
    if include_explorer:
        result["explorer"] = dict(version=1, utcOffsetSeconds=0, apps=["gemini"], accounts=[],
            models=["Example"], sessions=["fixture"], proofs=[""], rows=[
                [now-8*86400, 0, -1, 0, 0, 0, 0, 1,  50, 0, 0, 0, 1, 1],
                [now-10,      0, -1, 0, 0, 0, 0, 1, 100, 0, 0, 0, 1, 1]])
    return result

with tempfile.TemporaryDirectory() as root:
    os.environ.update(AI_USAGE_HUB_DATA_DIR=root, CODEX_HOME=os.path.join(root, "fake-home"), AI_USAGE_HUB_OFFLINE="1", AI_USAGE_HUB_MANUAL_RESTART="1")
    home = Path(os.environ["CODEX_HOME"])
    home.mkdir()
    config, auth = home / "config.toml", home / "auth.json"
    # Older Python installations may lack the optional parser for nonempty TOML.
    initial_config = b'model = "demo"' if sys.version_info >= (3, 11) else b''
    config.write_bytes(initial_config)
    initial_auth = b'{"tokens":{"account_id":"demo","access_token":"synthetic"}}'
    auth.write_bytes(initial_auth)
    import desktop_app as app
    # Capturing a synthetic login must never start a real CLI or contact a provider.
    import desktop_codex
    desktop_codex.codex_executable = lambda: "stub"
    desktop_codex._quota = lambda executable, raw, proxy: ({"planType": "plus"}, raw)
    app.engine.compute_payload = usage
    # Keep both native preferences inside this temporary profile.
    app.AUTOSTART = Path(root) / "autostart"
    app.is_autostart_enabled = app.AUTOSTART.is_file
    app.set_windows_autostart = lambda enabled: app.AUTOSTART.touch() if enabled else app.AUTOSTART.unlink(missing_ok=True)
    class Panel:
        enabled = False
        def observe(self, payload): pass
        def set_enabled(self, value): self.enabled = value
        def close(self): pass
    import release_updates
    release = dict(enabled=True, current=release_updates.CURRENT_VERSION, version='2.1.1', available=True, checkedAt=100,
                   notes='Example <b>local notes</b>', dismissed=False, error='')
    def check(action):
        if action in ('enable', 'disable'): release['enabled'] = action == 'enable'
        if action in ('dismiss', 'check'): release['dismissed'] = action == 'dismiss'
        return dict(release)
    release_updates.run = check
    app.open_dashboard_url = lambda url, *args, **kwargs: print(url)
    with app.Dashboard() as host:
        host.panel = Panel()
        host.check_update('poll')
        threading.Thread(target=host.serve_forever, daemon=True).start()
        print(f"http://127.0.0.1:{host.server_port}/#key={host.token}")
        for command in sys.stdin:
            if command.strip() == "check-files":
                current = config.read_bytes()
                if auth.read_bytes() != initial_auth:
                    print("unexpected auth change")
                elif current == initial_config:
                    print("original")
                else:
                    print("custom API" if b"https://service.invalid/v1" in current else "unexpected config")
        host.shutdown()
`;

// Exercise the installed browser code without launching Codex. Only this page
// replaces the accounts route, so switch and restore still test the actual server.
async function checkQuota(context, url) {
  const page = await context.newPage();
  const now = Date.UTC(2026, 11, 15, 10) / 1000;
  await page.clock.install({ time: new Date((now - 60) * 1000) });
  await page.clock.pauseAt(new Date(now * 1000));
  const rows = [
    { id: 'first', kind: 'account', active: true, label: 'One', plan: 'Pro100', five: 72, week: 83,
      reset5: now + 600, reset7: now + 86400, fetchedAt: now },
    { id: 'second', kind: 'account', active: false, label: 'Two', five: null, week: null }
  ];
  const polls = [];
  const next = { five: 37, week: 61, reset5: now + 5, reset7: now + 86400, fetchedAt: now };
  await page.route(new URL('/api/accounts', url).href, route => {
    const { action, scope, opened } = route.request().postDataJSON();
    if (action === 'pollQuota') {
      polls.push({ scope, opened });
      if (scope === 'all') Object.assign(rows[1], next);
    } else if (action !== 'list') return route.fulfill({ status: 400 });
    return route.fulfill({ json: { accounts: rows, busy: false } });
  });
  await page.goto(url + '&asterWindow=abcd1234abcd1234');
  assert.equal(new URL(page.url()).hash, '');
  assert.equal(await page.title(), 'Aster [abcd1234abcd1234]');
  await page.locator('#asterIdentity').getByText('72%').waitFor();
  assert.deepEqual(polls.at(-1), { scope: 'active', opened: true });
  assert.equal(await page.locator('#asterIdentity .as-type').innerText(), 'Pro100');
  // The usage chart and the account details should occupy separate columns
  // in a maximized window, then stack again on a small laptop or at high DPI.
  for (const [width, height] of [[1920,1080], [2560,1440], [1366,620], [900,620], [512,760], [488,620], [320,620]]) {
    // The test clock controls polling, but browser resize events use real frames.
    await page.evaluate(() => {
      window.afterResize = new Promise(resolve => window.addEventListener('resize', () => resolve(true), { once:true }));
    });
    await page.setViewportSize({width, height});
    await page.waitForFunction(() => window.afterResize, null, { polling: 20 });
    await page.locator('body.ready').waitFor();
    const layout = await page.evaluate(() => {
      const box = selector => document.querySelector(selector).getBoundingClientRect();
      const account = box('#asterIdentity'), plot = box('.hero');
      return {split: plot.right <= account.left, stacked: account.bottom <= plot.top,
        span: account.right - box('.desk-usage').left, header: box('.top').height,
        overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth};
    });
    assert.equal(layout.overflow, false, 'page overflow at ' + width);
    if (width >= 1920) {
      assert(layout.span >= width * .85, 'wide window leaves too much empty space at ' + width);
      assert(layout.header >= height * .085, 'controls did not scale to ' + height);
    }
    assert(width >= 900 ? layout.split : layout.stacked, 'unexpected dashboard layout at ' + width);
  }
  await page.setViewportSize({width: 488, height: 720});
  await page.click('#asterIdentity');
  await page.locator('#asList .as-item').nth(1).getByText('37%').waitFor();
  assert.deepEqual(polls.at(-1), { scope: 'all', opened: true });
  assert.equal(await page.locator('#asList .as-type').first().innerText(), 'Pro100');
  next.five = 36; // Distinguish the manager's poll from the list response.
  await page.click('#asManage');
  const second = page.locator('#asterManager .am-quota').nth(1);
  await second.filter({ hasText: '5h 36%' }).waitFor();
  assert.match(await page.locator('#asterManager .am-account').first().innerText(), /Pro100/);
  await page.clock.fastForward(6000);
  assert.equal(await page.title(), 'Aster');
  assert.match(await second.textContent(), /5h — · 7d 61%/);
  assert.match(await page.locator('#asterManager .am-quota').first().textContent(), /5h 72% · 7d 83%/);
  Object.assign(next, { five: 99, reset5: now + 18000, fetchedAt: now + 25 });
  await page.clock.fastForward(19001); // First scheduled poll at +25 s.
  await second.filter({ hasText: '5h 99% · 7d 61%' }).waitFor();
  assert.deepEqual(polls.at(-1), { scope: 'all', opened: false });
  // The manager stays open through a file sign-out. The selected profile
  // can be activated again but must remain available for recovery.
  const manager = page.locator('#asterManager');
  const first = manager.locator('.am-profile').first();
  const switchFirst = first.locator('[data-am-action=switch]');
  await first.locator('.am-current').waitFor();
  await first.locator('[data-am-action=remove]').waitFor();
  await manager.locator('[data-am-id=second][data-am-action=switch]').focus();
  Object.assign(rows[0], { active: false, canRemove: false });
  await page.clock.fastForward(25001);
  await switchFirst.waitFor();
  assert.equal(await first.locator('.am-current,[data-am-action=remove]').count(), 0);
  assert.equal(await manager.locator('[data-am-id=second][data-am-action=remove]').count(), 1);
  assert.equal(await manager.locator('[data-am-id=second][data-am-action=switch]:focus').count(), 1);
  rows[0].active = true;
  await page.clock.fastForward(25001);
  await first.locator('.am-current').waitFor();
  assert.equal(await switchFirst.count(), 0);
  Object.assign(next, { needsLogin:true, failed:true, stale:true });
  await page.clock.fastForward(25001);
  await manager.locator('[data-am-id=second][data-am-action=relogin]').waitFor();
  assert.equal(await manager.locator('[data-am-id=second][data-am-action=switch]').count(), 0);
  await manager.locator('[data-am-id=second][data-am-action=remove]').waitFor();
  assert.doesNotMatch(await second.textContent(), /\d+%/);
  assert.match(await second.textContent(), /需重新登录|Sign in again/);
  Object.assign(next, {needsLogin:false, failed:false, stale:false, fetchedAt:now+125});
  await page.clock.fastForward(25001);
  await manager.locator('[data-am-id=second][data-am-action=switch]').waitFor();
  assert.match(await second.textContent(), /99%/);
  await page.close();
}

async function check(browser) {
  const child = spawn(process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3'),
    ['-u', '-B', '-c', server], { cwd: process.env.AUH_TEST_PROGRAM || path.resolve(__dirname, '..'), stdio: ['pipe', 'pipe', 'inherit'] });
  const lines = readline.createInterface({ input: child.stdout });
  const nextWindow = async () => (await once(lines, 'line', { signal: AbortSignal.timeout(8000) }))[0];
  const checkFiles = async expected => {
    const result = nextWindow();
    child.stdin.write('check-files\n');
    assert.equal(await result, expected);
  };
  const exited = once(child, 'close');
  try {
    const url = await nextWindow(), origin = new URL(url).origin;
    const context = await browser.newContext({ locale: 'zh-CN', timezoneId: 'UTC' });
    context.setDefaultTimeout(5000);
    const errors = [];
    context.on('page', page => page.on('pageerror', e => errors.push(e.message)));
    context.on('response', r => {
      if (!r.ok()) errors.push([r.status(), new URL(r.url()).pathname,
        r.url().endsWith('/api/accounts') ? r.request().postDataJSON()?.action : null]);
    });
    await context.route('**/*', route => {
      const target = new URL(route.request().url());
      if (target.origin === origin) return route.continue();
      errors.push('Unexpected origin ' + target.origin);
      return route.abort();
    });
    const compact = await context.newPage();
    await compact.setViewportSize({ width: 450, height: 780 });
    await compact.goto(url);
    await compact.locator('html.compact body.ready').waitFor();
    assert(!new URL(compact.url()).hash);
    const action = (page, name) => page.locator('#asterManager [data-am-action="' + name + '"]').click();
    const manage = async page => {
      await page.click('#asterIdentity');
      await page.click('#asManage');
    };
    await manage(compact); // Empty picker opens the add screen directly.
    await action(compact, 'api');
    const form = compact.locator('#asterManager');
    const key = form.locator('[name=key]');
    const dummy = 'synthetic-' + Math.random().toString(36).slice(2);
    assert.equal(await key.getAttribute('type'), 'password');
    await form.locator('[name=baseURL]').fill('https://service.invalid/v1');
    await key.fill(dummy);
    await form.locator('[name=name]').fill('Lab');
    await action(compact, 'save');
    await action(compact, 'edit');
    assert.equal(await key.inputValue(), '');
    await action(compact, 'cancel');
    await action(compact, 'switch');
    await form.getByText('https://service.invalid/v1').waitFor();
    assert(!((await form.textContent()).includes(dummy)));
    await action(compact, 'cancel');
    await form.waitFor({ state: 'hidden' });
    await checkFiles('original');
    await compact.click('#asterIdentity');
    await compact.click('#asList [data-choose]');
    await action(compact, 'confirm-switch');
    await action(compact, 'done');
    await compact.locator('#asterIdentity .as-name').getByText('Lab').waitFor();
    await checkFiles('custom API');
    assert(!await compact.evaluate(s => [sessionStorage,localStorage].some(store =>
      JSON.stringify(store).includes(s)), dummy));
    await compact.click('[data-r=all]');
    assert.equal(await compact.getAttribute('#heroTokens', 'title'), '150');

    let full;
    async function open(button) {
      const [target] = await Promise.all([nextWindow(), compact.click(button)]);
      assert.equal(new URL(target).origin, origin);
      full = await context.newPage();
      await full.setViewportSize({ width: 1160, height: 800 });
      await full.goto(target);
      await full.locator('#layout').waitFor();
      assert(!new URL(full.url()).hash);
    }
    async function save(action) {
      const [response] = await Promise.all([
        full.waitForResponse(r => r.url().endsWith('/api/preferences') && r.request().method() === 'POST'),
        action(),
      ]);
      assert(response.ok());
      return response.json();
    }
    await compact.click('#releaseBanner [data-release=notes]');
    assert.equal(await compact.textContent('#releaseNotes .release-text'), 'Example <b>local notes</b>');
    assert.equal(await compact.locator('#releaseNotes b').count(), 0);
    await compact.click('#releaseNotes [data-release=close]');
    await compact.click('#releaseBanner [data-release=dismiss]');
    await compact.locator('#releaseBanner').waitFor({state:'hidden'});
    await open('#personalize');
    for (const toggle of ['launchAtLogin','floatingWindow']) {
      const selector = '[data-toggle="' + toggle + '"]';
      await full.click(selector);
      await full.locator(selector + '[aria-checked=true]:enabled').waitFor();
      const id = toggle === 'launchAtLogin' ? '#launchToggle' : '#floatingToggle';
      await compact.locator(id + ':checked').waitFor({state:'attached'});
    }
    const preview = full.frameLocator('#preview');
    await preview.locator('body.ready').waitFor();
    assert.equal(await preview.locator('#asterIdentity').count(), 0);
    assert.equal(await full.inputValue('#glass'), '92');
    const dark = await save(() => full.press('#glass', 'Home'));
    assert.equal(dark.preferences.glass, 0);
    await preview.locator('html[style*="--clarity: 0;"]').waitFor({ state: 'attached' });
    await save(() => full.fill('#totalFrom', '2026-12-15'));
    for (const view of [preview, compact]) {
      await view.locator('#heroTokens[title="100"]').waitFor();
    }
    await full.click('[data-tab=system]');
    await full.click('#releaseSettings [data-release=check]');
    await full.locator('#releaseBanner').waitFor();
    await full.click('#releaseSettings [data-release=auto]');
    await full.locator('#releaseSettings [data-release=auto][aria-checked=false]:enabled').waitFor();
    await full.locator('#releaseBanner').waitFor({state:'hidden'});
    await full.click('#releaseSettings [data-release=notes]');
    await full.locator('#releaseNotes[open]').waitFor();
    await full.click('#releaseNotes [data-release=close]');
    assert.equal(await full.locator('#barScope,#barStyle,[data-toggle=showInDock]').count(), 0);
    await save(() => full.selectOption('#lang', 'en'));
    await full.locator('html[lang=en]').waitFor();
    await full.close();

    // A reload has neither a URL key nor a fresh BroadcastChannel message.
    await compact.reload();
    await compact.locator('body.ready').waitFor();
    assert.equal(await compact.textContent('#openExplorerLabel'), 'Open full dashboard');
    assert.equal(await compact.evaluate(() => document.documentElement.style.getPropertyValue('--clarity')), '0');
    await compact.click('[data-r=all]');
    assert.equal(await compact.getAttribute('#heroTokens', 'title'), '100');
    await compact.selectOption('#scopeSelect', 'gemini');
    await compact.click('[data-r="7d"]');
    await open('#openExplorer');
    await full.locator('#rail [data-scope=gemini].on').waitFor();
    assert.equal(await full.textContent('h1'), 'Overview');
    assert.equal(await full.getAttribute('[data-range="7d"]', 'aria-pressed'), 'true');
    assert.equal(await full.getAttribute('#totalTokens', 'data-value'), '100');
    // On a 4K display the full panel fills the usable canvas and preserves chart coordinates.
    await full.setViewportSize({ width:3840, height:2160 });
    await full.waitForFunction(() => document.getElementById('page').getBoundingClientRect().width > 3000);
    assert(await full.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    await full.click('#rail [data-section=sessions]');
    await full.setViewportSize({ width:1160, height:800 });
    await full.locator('[data-pick-session="fixture"]').check();
    assert.equal(await full.getAttribute('#sessionTokens', 'data-value'), '100');
    await full.click('[data-range=all]');
    assert.equal(await full.getAttribute('#sessionTokens', 'data-value'), '150');
    await full.click('[data-do=sessionActivity]');
    assert.equal(await full.locator('[data-entry]').count(), 2);
    await full.locator('#asterIdentity .as-name').getByText('Lab').waitFor();
    await manage(full);
    await action(full, 'restore');
    await action(full, 'confirm-switch');
    await action(full, 'done');
    await checkFiles('original');
    const detail = full.locator('#asterManager');
    await manage(full);
    await action(full, 'remove'); // Inactive API, dismiss first.
    await detail.getByRole('button', {name:'Remove', exact:true}).waitFor();
    await action(full, 'cancel');
    await action(full, 'switch');
    await action(full, 'confirm-switch');
    await action(full, 'done');
    await checkFiles('custom API');
    await manage(full);
    await action(full, 'remove');
    await detail.getByRole('button', {name:'Restore and remove'}).waitFor();
    assert(!(await detail.textContent()).includes(dummy));
    await action(full, 'cancel');
    await checkFiles('custom API');
    await action(full, 'remove');
    await action(full, 'confirm-remove');
    await detail.locator('.am-empty').waitFor();
    await checkFiles('original');
    await action(full, 'add');
    await action(full, 'capture');
    await detail.locator('.am-current').waitFor();
    await action(full, 'remove');
    await detail.getByText(/current Codex sign-in/).waitFor();
    await action(full, 'confirm-remove');
    await detail.locator('.am-empty').waitFor();
    await checkFiles('original');
    await action(full, 'close');
    await compact.locator('#asterIdentity .as-name').getByText('Choose account').waitFor();
    await manage(compact);
    await compact.locator('#asterManager [data-am-action=capture]').waitFor();
    await action(compact, 'close');
    await full.close();
    await compact.close();
    await checkQuota(context, url);
    assert.deepEqual(errors, []);
    await context.close();
  } finally {
    child.stdin.end();
    const [code] = await exited;
    assert.equal(code, 0);
  }
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH });
  try {
    await check(browser);
    console.log('Desktop loopback smoke test passed');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
