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
      { id:'one', kind:'account', label:'Demo', active:true, five:0, week:64, plan:'Plus' },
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
  await page.evaluate(() => { payload.privacyMode = false; redraw(); });
  assert.match(await toggle.innerText(), /Demo/);
  assert.match(await toggle.innerText(), /0%/);
  await page.evaluate(()=>window.updateAccounts({...snapshot, showFiveHour:false}));
  assert.equal(await toggle.locator('.as-quota').count(),1);
  assert.match(await toggle.innerText(), /64%/);
  await page.evaluate(()=>window.updateAccounts(snapshot));
  await toggle.click();
  assert.equal(await page.locator('#asList .as-item').count(),2);
  assert.equal(await page.locator('.as-name b').count(),0);
  assert.equal(await page.locator('#asterPicker').evaluate(el=>el.scrollWidth>el.clientWidth),false);
  await page.click('#asRefresh');
  await page.evaluate(()=>window.updateAccounts({...snapshot,busy:true}));
  assert(await page.locator('[data-choose]').isDisabled());
  await page.evaluate(()=>window.updateAccounts(snapshot));
  await page.click('[data-choose]');
  await toggle.click();
  await page.click('#asManage');
  assert.deepEqual(await page.evaluate(()=>messages.filter(m=>m.action.startsWith('account'))),[
    {action:'accountRefresh',value:true},{action:'accountSwitch',value:'two'},{action:'accountManage',value:true}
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
