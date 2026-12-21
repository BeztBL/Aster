// Optional browser test. Install Playwright outside the application, then run
//   node tests/dashboard_smoke.cjs
// with Playwright on NODE_PATH and Chromium installed (playwright install chromium).
// CHROME_PATH can point to an existing Chrome executable instead.
// Set SCREENSHOTS to a directory to save the synthetic dashboard previews.
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright');

const dashboard = path.resolve(__dirname, '..', 'dashboard.html');
const asOf = Date.parse('2026-12-14T10:57:47Z') / 1000;
const series = Array.from({ length: 76 }, (_, i) => ({
  label: String(Math.floor(i / 4)).padStart(2, '0') + ':' + String(i % 4 * 15).padStart(2, '0'),
  cached: i < 4 ? 100 : 0, totalTokens: i < 4 ? 100 : 0, cumTokens: Math.min(i + 1, 4) * 100,
}));

function scope(tokens5m, age, values = {}) {
  const range = {
    inputTokens: 200, cacheReadTokens: 600, cacheWriteTokens: 200, outputTokens: 100,
    totalTokens: 1100, actualUSD: 1.20, uncachedUSD: 2, savedPercent: 40,
    steps: 19, conversationCount: 4, models: [{ name: 'Example', steps: 19, totalTokens: 1100, actualUSD: 1.20 }],
    ...values,
  };
  return {
    ranges: { today: range, '24h': range, '7d': range, month: range, all: range },
    activity: { tokens5m, steps5m: tokens5m ? 3 : 0, lastAt: age === null ? null : asOf - age },
    charts: { today_15m: series },
  };
}

const empty = scope(0, null, {
  steps: 0, models: [], inputTokens: 0, cacheReadTokens: 0, cacheWriteTokens: 0,
  outputTokens: 0, actualUSD: 0, uncachedUSD: 0, totalTokens: 0, conversationCount: 0,
});
const summary = { inferredTokens: 99, estimatedTokens: 301, profileDays: 1, profileTokens: 399, profileUSD: 0.25 };
const data = {
  asOf, updatedAt: '18:57:47', totalConversations: 4, codexSubscriptionMonthlyUSD: 20, countsByApp: { codex: 3, claude: 1 },
  scopes: {
    all: scope(320, 24, summary), codex: scope(248, 172, { ...summary, actualUSD: 1 }),
    claude: scope(72, 24, { actualUSD: 0.2 }), gemini: empty,
  },
  detectedSources: [{ client: 'codex', kind: 'account', accountSuffix: '1234abcd', status: 'detected' }],
  codexAccounts: [
    { key: 'acct:1', kind: 'account', label: 'ExampleAlias'.repeat(10), email: 'example@example.test', isActive: true, usage: { fiveHourRemaining: 20, weeklyRemaining: 35 } },
    { key: 'api:2', kind: 'api', label: 'Acme Labs', apiProvider: 'acme' },
    { key: 'api:3', kind: 'api', label: 'Acme Labs', apiProvider: 'acme', lastAttribution: 'switch' },
    { key: 'profile', kind: 'profile', label: '官网补录', labelEn: 'OpenAI Profile' },
    { key: 'unknown', kind: 'unknown', label: '未归属', labelEn: 'Unattributed' },
  ],
  codexAccountScopes: {
    'acct:1': scope(149, 213, { actualUSD: 0.3 }),
    'api:3': scope(99, 172, { actualUSD: 0.3, inferredTokens: 99 }),
    'api:2': scope(0, 3 * 86400, { actualUSD: 0.15 }),
    profile: scope(0, null, { ...summary, estimatedTokens: 0, totalTokens: 399, actualUSD: 0.25 }),
    unknown: scope(0, null, {
      ...empty.ranges.today, inputTokens: 1, totalTokens: 1, estimatedTokens: 1,
    }),
  },
};
data.codexAccountScopes.profile.ranges['24h'] = empty.ranges['24h'];

async function check(browser, lang, colorScheme, width, bridge) {
  const page = await browser.newPage({
    locale: lang === 'zh' ? 'zh-CN' : 'en-US', colorScheme, viewport: { width, height: 850 },
  });
  const errors = [];
  page.on('pageerror', error => errors.push(error));
  page.setDefaultTimeout(4000);
  // Intercept every request. Neither host mode contacts a real hub or reads its data.
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.pathname === '/') return route.fulfill({ path: dashboard });
    if (url.pathname === '/desktop_bridge.js') return route.fulfill({ path: path.join(path.dirname(dashboard), 'desktop_bridge.js') });
    if (url.pathname === '/api/usage') return route.fulfill({ json: data });
    return route.abort();
  });
  // Exercise the expanded legacy layout here. desktop_smoke.cjs runs the compact host.
  await page.addInitScript(() => { window.AUH_COMPACT = false; });
  if (bridge) await page.addInitScript(() => {
    window.webkit = { messageHandlers: { bridge: { postMessage() {} } } };
  });
  await page.goto('http://localhost/' + (bridge ? '' : '#key=fixture'));
  const update = payload => page.evaluate(value => window.updateDashboard(value), payload);
  if (bridge) await update(data);
  const text = id => page.locator('#' + id).innerText();
  const visible = id => page.locator('#' + id).isVisible();
  const layout = async () => {
    const overflow = await page.evaluate(() =>
      [...document.querySelectorAll('html,.stat .k,.stat .v,.recent span,#recentTime,.acct-chip,.amount,.jump,.acct-meta')]
        .filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 1)
        .map(el => [el.className, el.clientWidth, el.scrollWidth]));
    assert.deepEqual(overflow, [], lang + ' ' + width);
  };

  await page.locator('#recentActivity').waitFor();
  assert.match(await text('recentCount'), /^320 /);
  assert.match(await text('recentTime'), /24/);
  assert.match(await page.locator('#recentActivity').getAttribute('title'), lang === 'zh'
    ? /近 5 分钟.*最近记录.*分时图.*官网补录.*数据库汇总.*估算/
    : /5-minute total.*last logged event.*intraday charts.*profile imports.*database totals.*estimated event times/);
  assert.match(await text('cacheFacts'), /60%/);
  assert.equal(await visible('latestCodex'), true);
  assert.match(await text('latestCodex'), /Acme Labs\s*· 2/);
  assert.match(await text('latestCodex'), lang === 'zh' ? /切换推定/ : /Via switch/);
  assert.match(await text('basisLabel'), /99/);
  await page.click('#basisLabel');
  assert.match(await text('codexInferredNote'), lang === 'zh' ? /99.*切换.*会话.*额度/ : /99.*switch.*session.*quota/);
  assert.match(await text('footerInfo'), /Claude\s1.*Codex\s3/);
  assert.doesNotMatch(await text('footerInfo'), /Gemini|DeepSeek|Antigravity/);
  assert.match(await text('codexEstimateNote'), lang === 'zh' ? /301.*近 5 分钟.*图表/ : /301.*5 minutes.*charts/);
  assert.match(await text('codexProfileNote'), /OpenAI.*399/);
  await page.click('.token-details summary');
  assert.deepEqual(await page.locator('.stat .v').allTextContents(), ['200', '600', '200', '100']);
  assert.equal(await text('mixTotal'), '1.1K');
  await layout();
  await page.click('#basisLabel');
  await page.click('.token-details summary');
  if (process.env.SCREENSHOTS) await page.screenshot({
    path: path.join(process.env.SCREENSHOTS, lang + '-' + colorScheme + '-' + width + '.png'), fullPage: true,
  });

  await page.click('#latestCodex');
  assert.equal(await page.inputValue('#scopeSelect'), 'codex');
  assert.equal(await page.locator('[data-account="api:3"]').getAttribute('aria-pressed'), 'true');
  assert.match(await text('scopeCaption'), /Acme Labs · 2/);
  assert.match(await text('modelTitle'), /Acme Labs · 2/);
  assert.match(await text('recentCount'), /^99 /);
  const changed = structuredClone(data);
  // New engine snapshots already include stable suffixes for dashboard and HTML.
  changed.codexAccounts[1].label = 'Acme Labs · 1';
  changed.codexAccounts[2].label = 'Acme Labs · 2';
  changed.codexAccounts.reverse();
  changed.codexAccountScopes['acct:1'].activity.lastAt = asOf;
  changed.codexAccounts.find(acct => acct.key === 'acct:1').lastAttribution = 'quota';
  await update(changed);
  assert.equal(await text('scopeCaption'), 'Acme Labs · 2');
  assert.equal(await page.locator('[data-account="api:3"] .name').textContent(), 'Acme Labs · 2');
  assert.match(await text('recentCount'), /^99 /);
  assert.match(await page.locator('[data-account="acct:1"]').innerText(), lang === 'zh' ? /额度推定/ : /Via quota/);
  assert.equal(await page.locator('[data-account="api:3"]').getAttribute('aria-pressed'), 'true');
  await layout();
  await update(data);
  assert.equal(await page.locator('.latest').count(), 1);
  assert.equal(await page.locator('[data-account="acct:1"] .configured').count(), 1);
  assert.equal(await page.locator('[data-account="api:3"] .latest').count(), 1);
  assert.equal(await page.locator('[data-account="api:3"] .configured').count(), 0);
  await page.click('[data-account="all"]');
  assert.match(await text('recentCount'), /^248 /);
  assert.match(await text('recentTime'), /2/);
  const snapshot = async suffix => {
    if (process.env.SCREENSHOTS) await page.screenshot({
      path: path.join(process.env.SCREENSHOTS, [lang, colorScheme, width, suffix].join('-') + '.png'), fullPage: true,
    });
  };
  await snapshot('codex');
  await page.click('#acctMore');
  assert.equal(await page.locator('.acct-chip').count(), 5);
  await page.click('[data-account="acct:1"]');
  assert.match(await text('recentCount'), /^149 /);
  assert.match(await text('middleCard'), lang === 'zh' ? /缓存额度.*20%.*35%/s : /Cached quota.*20%.*35%/s);
  assert.doesNotMatch(await page.locator('#codexAcctChips').innerHTML(), /example@example/);
  assert.equal(await visible('codexEstimateNote'), false);
  assert.equal(await visible('codexProfileNote'), false);
  await layout();
  await page.click('[data-account="api:2"]');
  assert.match(await text('recentCount'), /^0 /);
  assert.match(await text('recentTime'), /3/);
  assert.equal(await page.locator('.has-usage').count(), 0);
  await page.click('[data-account="unknown"]');
  await page.click('#basisLabel');
  assert.equal(await visible('codexEstimateNote'), true);
  assert.equal(await text('mixTotal'), '1');
  assert.match(await text('recentCount'), /^0 /);
  assert.equal(await text('recentTime'), lang === 'zh' ? '暂无 Token 明细' : 'No token events');
  await page.click('[data-account="profile"]');
  assert.equal(await text('recentTime'), lang === 'zh' ? '暂无 Token 明细' : 'No token events');
  await page.click('[data-r="24h"]');
  assert.equal(await visible('codexProfileNote'), false);
  assert.equal(await page.locator('[data-account="profile"]').getAttribute('aria-pressed'), 'true');
  await page.click('[data-account="all"]');
  await page.click('[data-r="month"]');
  await page.click('[data-account="acct:1"]');
  await page.selectOption('#scopeSelect', 'gemini');
  assert.equal(await text('cacheFacts'), '');
  const masked = structuredClone(data);
  masked.privacyMode = true;
  masked.codexAccounts[0].label = 'Account …00000001';
  await update(masked);
  assert.doesNotMatch(await page.locator('body').innerHTML(), /ExampleAlias|1234abcd|example@example/);
  await page.selectOption('#scopeSelect', 'codex');
  await page.click('[data-account="acct:1"]');
  assert.doesNotMatch(await page.locator('body').innerHTML(), /ExampleAlias|1234abcd|example@example/);
  await update({ ...masked, codexAccounts: [], detectedSources: [] });
  assert.equal(await visible('codexAccountSection'), false);
  assert.equal(await visible('codexProfileNote'), true);
  assert.equal(await visible('codexEstimateNote'), true);
  assert.equal(await page.locator('#sourceList li').count(), 0);

  await page.selectOption('#scopeSelect', 'all');
  const tie = structuredClone(data);
  tie.codexAccountScopes['api:2'].activity.lastAt = asOf - 172;
  tie.codexAccountScopes['acct:1'].activity.lastAt = asOf + 1;
  tie.scopes.all.ranges.month.actualUSD = 12345678.99;
  tie.scopes.all.activity.tokens5m = 987654321;
  await update(tie);
  assert.match(await text('latestCodex'), lang === 'zh' ? /2 个来源/ : /2 sources/);
  await layout();
  await page.click('#latestCodex');
  assert.equal(await page.locator('[data-account="all"]').getAttribute('aria-pressed'), 'true');
  assert.equal(await page.locator('.latest').count(), 2);
  await page.selectOption('#scopeSelect', 'all');
  const unresolved = structuredClone(data);
  Object.assign(unresolved.codexAccounts[2], {
    label: 'Acme Labs · 配置未确认', labelEn: 'Acme Labs · Unconfirmed profile',
    unresolved: true, lastAttribution: 'unresolved',
  });
  await update(unresolved);
  assert.match(await page.locator('#latestCodex').textContent(), lang === 'zh'
    ? /Acme Labs · 配置未确认.*待确认/s : /Acme Labs · Unconfirmed profile.*Unconfirmed/s);
  assert.doesNotMatch(await text('latestCodex'), lang === 'zh' ? /切换推定/ : /Via switch/);
  await layout();
  unresolved.codexAccountScopes.unknown.activity.lastAt = asOf;
  await update(unresolved);
  assert.match(await text('latestCodex'), lang === 'zh' ? /待确认/ : /Unconfirmed/);
  assert.equal(await page.locator('#latestCodex').getAttribute('data-target'), 'unknown');
  await page.click('#langBtn');
  assert.match(await text('recentLabel'), lang === 'en' ? /近 5 分钟/ : /5 min/);
  const refreshed = structuredClone(data);
  refreshed.scopes.all = scope(1, 0, { cacheWriteTokens: 100, inputTokens: 0, cacheReadTokens: 0 });
  await update(refreshed);
  assert.equal(await text('recentCount'), lang === 'en' ? '1 Token' : '1 token');
  assert.match(await text('recentTime'), lang === 'en' ? /刚刚/ : /just now/);
  assert.match(await text('cacheFacts'), / 0%/);
  await layout();
  // Older snapshots have one combined cache field and no real-time activity.
  delete refreshed.scopes.all.activity;
  delete refreshed.asOf;
  delete refreshed.scopes.all.ranges.month.cacheWriteTokens;
  await update(refreshed);
  assert.equal(await visible('recentActivity'), false);
  assert.equal(await visible('latestCodex'), false);
  assert.equal(await page.locator('.stat').count(), 3);
  assert.doesNotMatch(await text('cacheFacts'), /Cache hit|缓存命中/);
  assert.doesNotMatch(await page.locator('body').innerText(), /undefined/);
  assert.deepEqual(errors, []);
  await page.close();
  console.log('OK', lang, colorScheme, width, bridge ? 'bridge' : 'browser');
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH });
  try {
    for (const config of [
      ['zh', 'dark', 428, true], ['en', 'light', 320, false], ['en', 'dark', 375, true],
      ['zh', 'light', 428, true], ['zh', 'light', 320, true], ['en', 'dark', 640, false],
    ]) await check(browser, ...config);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
