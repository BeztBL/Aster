// Playwright with a mock bridge only. Never calls the native switch service.
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const { pathToFileURL } = require('node:url');
const path = require('node:path');
async function check(browser, compact, lang) {
  const page = await browser.newPage({ viewport: { width: compact ? 428 : 920, height: 610 } });
  page.setDefaultTimeout(4500);
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.route(/^https?:/, route => route.abort());
  await page.addInitScript(compact => {
    window.AUH_NATIVE = window.ASTER_ACCOUNTS = true;
    window.AUH_COMPACT = compact;
    window.messages = [];
    window.webkit = { messageHandlers: { bridge: { postMessage: m => window.messages.push(m) } } };
  }, compact);
  const file = compact ? 'dashboard.html' : 'explorer.html';
  await page.goto(pathToFileURL(path.resolve(__dirname, '../..',file)).href);
  await page.evaluate(lang => {
    window.snapshot = { busy:false, accounts:[
      { id:'one', kind:'account', label:'Demo', active:true, five:0, week:64, plan:'Pro100' },
      { id:'two', kind:'api', label:'<b>Lab</b>', active:false, five:null, week:null },
    ]};
    window.updateAccounts(snapshot);
    const scope = { ranges:{today:{},month:{},all:{}} };
    window.payload = { privacyMode:true, asOf:1760000000, updatedAt:'12:00', codexAccounts:[], scopes:{all:scope},
      explorer:{version:1,utcOffsetSeconds:0,apps:[],accounts:[],models:[],sessions:[],proofs:[],rows:[]} };
    window.redraw = () => window.updateDashboard(payload,'compact_today',false,false,'all',lang);
    redraw();
  },lang);
  const toggle = page.locator('#asterIdentity');
  assert(!((await toggle.innerText()).includes('Demo')));
  assert.equal(await toggle.locator('.as-type').count(),0);
  await page.evaluate(() => { payload.privacyMode = false; redraw(); });
  assert.match(await toggle.innerText(), /Demo/);
  assert.equal(await toggle.locator('.as-type').innerText(),'Pro100');
  assert.match(await toggle.innerText(), /0%/);
  await page.evaluate(()=>window.updateAccounts({...snapshot, showFiveHour:false}));
  assert.equal(await toggle.locator('.as-quota').count(),1);
  assert.match(await toggle.innerText(), /64%/);
  await page.evaluate(()=>window.updateAccounts(snapshot));
  // Retain display compatibility with cached data from older app versions.
  assert.match(await toggle.innerText(), /缓存|Cached/);
  // A ledger scan can still name the previous profile after the live login disappears.
  await page.evaluate(compact => {
    const scope = payload.scopes.all;
    payload.scopes.codex = scope;
    payload.codexAccounts = [{key:'test-active',kind:'account',label:'Demo',isActive:true}];
    payload.codexAccountScopes = {'test-active':scope};
    payload.explorer.accounts = ['test-active'];
    snapshot.accounts[0].usageKey = 'test-active';
    redraw();
    if (compact) selectScope('codex');
    window.updateAccounts(snapshot);
  },compact);
  const selected = async () => compact
    ? !!(await page.locator('#codexAcctChips .configured').count())
    : /已选中|Selected/.test(await page.locator('#account option[value="test-active"]').innerText());
  assert(await selected());
  if (!compact) {
    await page.selectOption('#account','test-active');
    await page.focus('#account');
  }
  await page.evaluate(() => window.updateAccounts({accounts:snapshot.accounts.map(a=>({...a,active:false}))}));
  assert(!(await selected()));
  if (!compact) {
    assert.equal(await page.inputValue('#account'),'test-active');
    assert.equal(await page.evaluate(()=>document.activeElement.id),'account');
    assert.doesNotMatch(await page.getAttribute('#account','title'),/已选中|Selected/);
  }
  await page.evaluate(()=>window.updateAccounts(snapshot));
  assert(await selected());
  await page.clock.install({ time: new Date('2026-01-01T12:00:00Z') });
  await page.clock.pauseAt(new Date('2026-01-01T12:00:30Z'));
  await page.evaluate(() => {
    const now = Date.now() / 1000;
    window.quotaChanges = 0;
    window.refreshAsterQuota = () => { window.quotaChanges++; };
    snapshot.accounts = [
      {...snapshot.accounts[0], usageKey:'test-active', fetchedAt:now, reset5:now+30, reset7:now+80000},
      {id:'three', kind:'account', label:'Studio', usageKey:'test-other', fetchedAt:now-120,
       week:81, five:55, reset5:now+300, reset7:now+180000, failed:true, stale:true},
      {...snapshot.accounts[1], week:80, five:80},
      ...Array.from({length:6},(_,i)=>({id:'extra'+i,kind:'account',label:'Quota '+i,week:70,five:19,
        fetchedAt:now-700, refreshing:i === 0, stale:i > 0}))
    ];
    window.updateAccounts(snapshot);
  });
  assert.equal(await page.evaluate(()=>quotaChanges),1);
  assert.match(await toggle.innerText(), /(?:已更新|Updated) · \d\d:\d\d:\d\d/);
  assert.equal(await page.evaluate(()=>AsterControls.quotaFor('test-other').week),81);
  assert.equal(await page.evaluate(()=>AsterControls.quotaFor(undefined)),undefined);
  assert.equal(await page.evaluate(()=>AsterControls.quotaFor('unknown')),undefined);
  if (compact) {
    await page.setViewportSize({width:320,height:480});
    assert(await toggle.evaluate(n=>n.scrollWidth<=n.clientWidth));
  }
  await toggle.click();
  const items = page.locator('#asList .as-item');
  assert.equal(await items.count(),9);
  assert.equal(await items.first().locator('.as-type').innerText(),'Pro100');
  assert.equal(await items.nth(2).locator('.as-type').innerText(),'API');
  assert.equal(await page.locator('.as-name b').count(),0);
  assert.match(await items.nth(1).innerText(), /刷新失败|Failed/);
  assert.match(await items.nth(1).innerText(), /81%/);
  assert.equal(await items.nth(2).locator('.as-quota').count(),0);
  assert.match(await items.nth(2).innerText(), /不支持|unavailable/);
  assert.match(await items.nth(3).innerText(), /刷新中|Updating/);
  assert.match(await items.nth(4).innerText(), /缓存|Cached/);
  assert(await page.locator('#asterPicker, #asList').evaluateAll(nodes=>nodes.every(el=>el.scrollWidth<=el.clientWidth)));
  await page.click('#asRefresh');
  // In-place updates keep the selected button and scroll position intact.
  assert(await page.evaluate(()=>{
    const selected = document.querySelector('#asList [data-choose="7"]');
    selected.focus();
    const list = document.getElementById('asList');
    list.scrollTop = 135;
    const top = list.scrollTop;
    snapshot.accounts[0].refreshing = true;
    snapshot.accounts[1].week = 68;
    snapshot.accounts[1].stale = snapshot.accounts[1].failed = false;
    window.updateAccounts(snapshot);
    return top > 0 && list.scrollTop === top && document.activeElement === selected && !selected.disabled;
  }));
  assert.match(await items.nth(0).innerText(), /刷新中|Updating/);
  assert.match(await items.nth(1).innerText(), /68%/);
  await page.clock.fastForward(31000);
  assert.equal(await page.evaluate(()=>AsterControls.quotaFor('test-active').five),null);
  assert.equal(await page.evaluate(()=>AsterControls.quotaFor('test-active').week),64);
  assert.equal(await page.evaluate(()=>quotaChanges),3);
  assert.equal(await items.first().locator('.as-quota b').first().textContent(),'—');
  assert.equal(await items.first().locator('.as-quota b').last().textContent(),'64%');
  assert.doesNotMatch(await toggle.getAttribute('title'), /0%/);
  await page.evaluate(()=>{
    snapshot.accounts[1].needsLogin = true;
    window.updateAccounts(snapshot);
  });
  assert.match(await items.nth(1).innerText(), /需重新登录|Sign in again/);
  assert.doesNotMatch(await items.nth(1).innerText(), /\d+%/);
  assert.equal(await page.evaluate(()=>AsterControls.quotaFor('test-other').week), null);
  assert.match(await items.nth(1).locator('button').innerText(), /管理|Manage/);
  await page.evaluate(()=>{
    snapshot.accounts[1].needsLogin = false;
    window.updateAccounts({...snapshot,busy:true});
  });
  assert(await page.locator('[data-choose]').first().isDisabled());
  await page.evaluate(()=>window.updateAccounts(snapshot));
  await page.click('[data-choose="2"]');
  await toggle.click();
  await page.click('#asManage');
  await toggle.click();
  await page.keyboard.press('Escape');
  await page.waitForFunction(()=>document.getElementById('asterIdentity').getAttribute('aria-expanded')==='false');
  const open = {action:'accountPicker',value:true}, close = {action:'accountPicker',value:false};
  assert.deepEqual(await page.evaluate(()=>messages.filter(m=>m.action.startsWith('account'))),[
    open,{action:'accountRefresh',value:true},close,{action:'accountSwitch',value:'two'},
    open,close,{action:'accountManage',value:true},open,close
  ]);
  assert.deepEqual(errors,[]);
  await page.close();
}
(async()=>{
  const browser = await chromium.launch({executablePath:process.env.CHROME_PATH});
  try {
    for (const compact of [true,false]) for (const lang of ['zh','en']) await check(browser,compact,lang);
    console.log('Aster account controls passed on both views in Chinese and English.');
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
