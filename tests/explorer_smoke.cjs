// Optional browser test. Run node tests/explorer_smoke.cjs with Playwright on
// NODE_PATH and Chromium installed, or set CHROME_PATH to a Chrome executable.
const assert = require('node:assert/strict');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright');

const explorerURL = pathToFileURL(path.resolve(__dirname, '..', 'explorer.html')).href;
const asOf = Date.parse('2026-12-15T10:57:47Z') / 1000;
const midnight = Date.parse('2026-12-15T00:00:00+08:00') / 1000;
const today = '2026-12-15';

function fixture(totalFrom = '') {
  function scope(totalTokens, actualUSD, steps, lastAt, tokens5m, previous = 0) {
    const current = { totalTokens, actualUSD, steps };
    const month = previous ? { totalTokens: totalTokens + previous, actualUSD: actualUSD + 1, steps: steps + 1 } : current;
    return { ranges: { today: current, month, all: totalFrom ? current : month }, activity: { lastAt, tokens5m } };
  }
  return {
    asOf, totalFrom, updatedAt: '18:57:47',
    scopes: {
      all: scope(650, 15, 4, asOf - 10, 300, 100),
      codex: scope(450, 11, 3, asOf - 10, 300), claude: scope(200, 4, 1, asOf - 300, 0, 100),
    },
    codexAccounts: [
      { key: 'acct', kind: 'account', label: 'Example', isActive: true },
      { key: 'api', kind: 'api', label: 'Studio' },
    ],
    codexAccountScopes: { acct: scope(150, 3, 2, midnight + 60, 0), api: scope(300, 8, 1, asOf - 10, 300) },
    explorer: {
      version: 1, utcOffsetSeconds: 28800, apps: ['codex', 'claude'], accounts: ['acct', 'api'],
      models: ['ExampleModel', 'Other'], sessions: ['shared123', 'single456', 'claude789'], proofs: ['', 'event', 'switch'],
      // Session 0 changes model and account. Session 1 stays on the subscription.
      rows: [
        [midnight - 0.0001, 1, -1, 1, 2, 0, 0, 1, 100, 0, 0, 0, 1, 1],
        [midnight,          0,  0, 0, 0, 0, 1, 1,  50, 0, 0, 50, 2, 2],
        [midnight + 60,     0,  0, 0, 1, 0, 1, 1,  50, 0, 0, 0, 1, 1],
        [asOf - 300,        1, -1, 1, 2, 0, 0, 1, 200, 0, 0, 0, 4, 4],
        [asOf - 10,         0,  1, 1, 0, 0, 2, 1, 100, 80, 20, 100, 8, 9],
      ],
    },
  };
}

async function check(browser, lang, colorScheme) {
  const page = await browser.newPage({
    locale: lang === 'zh' ? 'zh-CN' : 'en-US', timezoneId: 'Asia/Shanghai', colorScheme,
    viewport: { width: 840, height: 550 },
  });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.setDefaultTimeout(4000);
  await page.route(/^https?:/, route => route.abort());
  await page.addInitScript(() => {
    window.outbox = [];
    window.webkit = { messageHandlers: { bridge: { postMessage: msg => window.outbox.push(structuredClone(msg)) } } };
  });
  const find = selector => page.locator(selector);
  const click = selector => find(selector).click();
  const select = selection => page.evaluate(s => window.applySelection(s), selection);
  const update = totalFrom => page.evaluate(({ data, lang }) => {
    window.updateDashboard(data, 'compact_month', false, false, 'all', lang);
  }, { data: fixture(totalFrom), lang });
  const saved = () => page.evaluate(() => window.outbox.filter(m => m.action === 'setPreferences').at(-1).value);
  const checkTheme = async target => {
    const root = target.locator('html');
    assert.equal(await root.getAttribute('data-theme'), 'cosmos');
    assert.equal(await root.evaluate(el => getComputedStyle(el).colorScheme), 'dark');
    assert.equal(await target.locator('button[data-palette]').count(), 0);
  };
  const stats = async (...expected) => {
    const actual = await Promise.all(['totalTokens', 'actualUSD', 'steps', 'conversations']
      .map(async id => Number(await find('#' + id).getAttribute('data-value'))));
    assert.deepEqual(actual, expected);
  };
  const fits = async () => {
    const overflow = await find('html,#main,#page,.panel,.numbers,.title,.entry,.moneygrid').evaluateAll(elements =>
      elements.filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 1).map(el => el.id || el.className));
    assert.deepEqual(overflow, []);
  };

  await page.goto(explorerURL);
  await page.evaluate(() => window.applyPreferences({ palette: 'iris' }));
  await select({ scope: 'codex', account: 'api', range: 'today', view: 'grid', metric: 'usd', section: 'overview' });
  await update();
  await checkTheme(page);
  assert.equal(await find('h1').textContent(), lang === 'zh' ? '用量概览' : 'Overview');
  await stats(300, 8, 1, 1);
  for (const key of ['range=today', 'view=grid', 'metric=usd']) {
    assert.equal(await find('[data-' + key + ']').getAttribute('aria-pressed'), 'true');
  }
  await find('#plot svg').waitFor();
  await fits();
  await click('[data-model=Other]');
  await find('#proof').selectOption('switch');
  assert.equal(await find('[data-entry]').count(), 1);
  await click('[data-expand]');
  await find('#detail-0').waitFor();
  assert.equal(await find('[data-expand]').getAttribute('aria-expanded'), 'true');
  await click('[data-session]');
  await update();
  for (const [id, value] of [['account', 'all'], ['model', ''], ['proof', '']]) {
    assert.equal(await find('#' + id).inputValue(), value);
  }
  assert.equal(await find('[data-entry]').count(), 2);
  assert.equal(await find('[data-entry] [title="API · Studio"]').count(), 1);
  assert.equal(await find('[data-entry] [title="Example"]').count(), 1);
  await fits();
  await click('#rail [data-section=overview]');
  await stats(400, 10, 2, 1);
  await click('[data-do=clearSession]');
  await stats(450, 11, 3, 2);
  await select({ range: '24h', gran: 'h24_15m', view: 'trend' });
  await find('#plot svg').waitFor();
  assert.match(await find('#totalTokens + small .good').textContent(), /[+]300$/);
  assert.match(await find('#plotFoot').textContent(), /\/ 96\s*$/);
  await select({ range: 'custom', from: '2026-12-14', to: '2026-12-14' });
  await stats(100, 1, 1, 1);

  await click('#rail [data-section=settings]');
  const preview = page.frameLocator('#preview');
  await preview.locator('body.ready').waitFor();
  await fits();
  await checkTheme(page);
  await checkTheme(preview);
  // A drag previews the material without sending a preference write for each pixel.
  const glass = find('#glass');
  const strength = target => target.locator('html').evaluate(el => el.style.getPropertyValue('--clarity'));
  assert.equal(await glass.inputValue(), '92');
  assert.equal(await strength(page), '0.92');
  const saves = () => page.evaluate(() => window.outbox.filter(m => m.action === 'setPreferences').length);
  const beforeDrag = await saves();
  await glass.evaluate(input => {
    input.value = '100';
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
  await preview.locator('html[style*="--clarity: 1;"]').waitFor({ state: 'attached' });
  assert.equal(await strength(page), '1');
  assert.equal(await saves(), beforeDrag);
  await glass.dispatchEvent('change');
  assert.equal((await saved()).glass, 100);
  await glass.press('Home');
  assert.equal((await saved()).glass, 0);
  assert.equal(await strength(page), '0');
  await preview.locator('html[style*="--clarity: 0;"]').waitFor({ state: 'attached' });
  for (const [key, id] of Object.entries({ showChart: 'chartStage', showMix: 'appDistribution',
    showRecent: 'recentActivity', showSource: 'latestCodex', showPayback: 'planStrip' })) {
    const panel = preview.locator('#' + id);
    await panel.waitFor();
    await click('[data-toggle=' + key + ']');
    await panel.waitFor({ state: 'hidden' });
  }
  const claude = preview.locator('#scopeSelect option[value=claude]');
  await claude.waitFor({ state: 'attached' });
  await click('[data-platform=claude]');
  await claude.waitFor({ state: 'detached' });
  assert.equal(await preview.locator('#heroTokens').getAttribute('title'), '650');
  await click('[data-do=showAll]');
  await claude.waitFor({ state: 'attached' });
  await find('#totalFrom').fill(today);
  await preview.locator('#totalPending').waitFor();
  await update(today);
  await preview.locator('#totalPending').waitFor({ state: 'hidden' });
  assert.equal(await preview.locator('#heroTokens').getAttribute('title'), '650');
  await select({ section: 'overview', range: 'all' });
  assert.equal(await find('#from').inputValue(), today);
  assert.equal(await find('#to').inputValue(), today);
  await stats(650, 15, 4, 3);
  await click('[data-range=all]');
  await stats(750, 16, 5, 3);
  await click('#rail [data-section=settings]');
  await click('[data-do=clearDate]');
  assert.equal((await saved()).totalFrom, '');
  await update();

  await click('.seg [data-tab=plans]');
  await fits();
  assert.equal(await find('#amount-codex strong').textContent(), '$3.00');
  for (const [key, value] of [['fee', '50'], ['override', '0']]) {
    const input = find('[data-' + key + '=codex]');
    await input.fill(value);
    await input.blur();
  }
  assert.equal(await find('#return-codex').textContent(), '—');
  await click('[data-do=earlier]');
  assert.equal(await find('[data-override=codex]').inputValue(), '');
  const prefs = await saved();
  assert.equal('palette' in prefs, false);
  assert.equal(prefs.glass, 0);
  assert.deepEqual(prefs.overrides, { '2026-12': { codex: 0 } });
  await page.reload();
  // Settings from older installations can still include a palette.
  await page.evaluate(p => window.applyPreferences({ ...p, palette: 'sunset' }), prefs);
  await select({ section: 'plans' });
  await update();
  await checkTheme(page);
  assert.equal(await find('#return-codex').textContent(), '—');
  await click('[data-do=reset-codex]');
  assert.equal(await find('#return-codex strong').textContent(), '6%');
  assert.deepEqual((await saved()).overrides, {});
  await click('.seg [data-tab=display]');
  await preview.locator('body.ready').waitFor();
  await checkTheme(preview);
  assert.equal(await find('[data-toggle][aria-checked=false]').count(), 5);
  assert.equal(await glass.inputValue(), '0');
  assert.equal(await strength(preview), '0');
  await click('[data-toggle=showChart]');
  await preview.locator('#chartStage').waitFor();
  await click('.seg [data-tab=system]');
  await fits();
  const otherLang = lang === 'zh' ? 'en' : 'zh';
  await find('#lang').selectOption(otherLang);
  assert.deepEqual(await page.evaluate(() => window.outbox.at(-1)), { action: 'setLang', value: otherLang });
  assert.deepEqual(errors, []);
  await page.close();
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH });
  try {
    await check(browser, 'zh', 'dark');
    await check(browser, 'en', 'light');
    console.log('Explorer smoke test passed');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
