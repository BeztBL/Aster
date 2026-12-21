// Optional: node tests/desktop_smoke.cjs with Playwright and Chromium (or CHROME_PATH).
// Exercise the actual loopback routes, response headers and browser bridge. Only
// the data source and OS window launcher are replaced, so no user logs are read.
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const path = require('node:path');
const readline = require('node:readline');
const { chromium } = require('playwright');

const server = `
import os, sys, tempfile, threading
from datetime import datetime, timezone

def usage(include_explorer=False, total_from="", **kwargs):
    now = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc).timestamp()
    current = dict(totalTokens=100, actualUSD=1, steps=1)
    total = current if total_from else dict(totalTokens=150, actualUSD=2, steps=2)
    scope = dict(ranges={"today": current, "7d": current, "month": total, "all": total})
    result = dict(asOf=now, totalFrom=total_from, updatedAt="10:00:00",
                  scopes=dict(all=scope, gemini=scope), codexAccounts=[])
    if include_explorer:
        result["explorer"] = dict(version=1, utcOffsetSeconds=0, apps=["gemini"], accounts=[],
            models=["Example"], sessions=["fixture"], proofs=[""], rows=[
                [now-8*86400, 0, -1, 0, 0, 0, 0, 1,  50, 0, 0, 0, 1, 1],
                [now-10,      0, -1, 0, 0, 0, 0, 1, 100, 0, 0, 0, 1, 1]])
    return result

with tempfile.TemporaryDirectory() as root:
    os.environ.update(AI_USAGE_HUB_DATA_DIR=root, AI_USAGE_HUB_OFFLINE="1")
    import desktop_app as app
    app.engine.compute_payload = usage
    app.is_autostart_enabled = lambda: False
    app.open_dashboard_url = lambda url, *args, **kwargs: print(url)
    with app.Dashboard() as host:
        threading.Thread(target=host.serve_forever, daemon=True).start()
        print(f"http://127.0.0.1:{host.server_port}/#key={host.token}")
        sys.stdin.readline()
        host.shutdown()
`;

async function check(browser) {
  const child = spawn(process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3'),
    ['-u', '-B', '-c', server], { cwd: process.env.AUH_TEST_PROGRAM || path.resolve(__dirname, '..'), stdio: ['pipe', 'pipe', 'inherit'] });
  const lines = readline.createInterface({ input: child.stdout });
  const nextWindow = async () => (await once(lines, 'line', { signal: AbortSignal.timeout(8000) }))[0];
  const exited = once(child, 'close');
  try {
    const url = await nextWindow(), origin = new URL(url).origin;
    const context = await browser.newContext({ locale: 'zh-CN', timezoneId: 'UTC' });
    context.setDefaultTimeout(5000);
    const errors = [];
    context.on('page', page => page.on('pageerror', e => errors.push(e.message)));
    context.on('response', r => { if (!r.ok()) errors.push([r.status(), new URL(r.url()).pathname]); });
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
    await open('#personalize');
    const preview = full.frameLocator('#preview');
    await preview.locator('body.ready').waitFor();
    assert.equal(await full.inputValue('#glass'), '92');
    const dark = await save(() => full.press('#glass', 'Home'));
    assert.equal(dark.preferences.glass, 0);
    await preview.locator('html[style*="--clarity: 0;"]').waitFor({ state: 'attached' });
    await save(() => full.fill('#totalFrom', '2026-12-15'));
    for (const view of [preview, compact]) {
      await view.locator('#heroTokens[title="100"]').waitFor();
    }
    await full.click('[data-tab=system]');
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
