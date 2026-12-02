'use strict';
// Controlled tests only; not evidence of device or live data.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
(async () => {
  const status = {textContent: ''};
  const list = {children: [], replaceChildren() { this.children = []; }, append(child) { this.children.push(child); }};
  const listeners = {};
  const document = {hidden: false, getElementById: id => id === 'history-status' ? status : id === 'history-list' ? list : null,
    createElement: () => ({textContent: ''}), addEventListener: (name, cb) => { listeners[name] = cb; }};
  let next = {ok: true, json: async () => ({enabled: false, observations: []})};
  let interval;
  const ctx = {document, AbortController, Date, Number,
    setTimeout: () => 1, clearTimeout: () => {}, setInterval: cb => { interval = cb; },
    fetch: async () => next};
  const tick = () => new Promise(resolve => setImmediate(resolve));
  vm.runInNewContext(fs.readFileSync(__dirname + '/history.js', 'utf8'), ctx);
  await tick();
  assert.match(status.textContent, /recording is off/);
  next = {ok: true, json: async () => ({enabled: true, observations: [
    {observed_at: 1767225600, asset: 'EUR/USD', market_type: 'NORMAL'},
    {observed_at: 1767225660, asset: '<img>', market_type: 'NORMAL'}]})};
  interval(); await tick();
  assert.equal(list.children.length, 2);
  assert.match(list.children[0].textContent, /EUR\/USD · NORMAL · UNVERIFIED/);
  assert.match(list.children[1].textContent, /<img>/); // textContent, not HTML
  document.hidden = true; listeners.visibilitychange();
  assert.equal(list.children.length, 0);
  next = {ok: false};
  document.hidden = false; listeners.visibilitychange(); await tick();
  assert.equal(status.textContent, 'History unavailable.');
  // Separate view accepts only hypothetical records and ignores forged broker claims.
  const outStatus = {textContent: ''};
  const outList = {children: [], replaceChildren() { this.children = []; }, append(child) { this.children.push(child); }};
  const change = {};
  const filter = {value: 'HYPOTHETICAL_BACKTEST', addEventListener: (name, cb) => { change[name] = cb; }};
  const accountChange = {};
  const account = {value:'UNKNOWN', addEventListener:(name, cb) => { accountChange[name] = cb; }};
  const listeners2 = {};
  const doc2 = {hidden: false, getElementById: id => ({'history-status':status, 'history-list':list,
    'outcome-status':outStatus, 'outcome-list':outList, 'outcome-filter':filter, 'outcome-account':account})[id] || null,
    createElement: () => ({textContent: ''}), addEventListener: (name, cb) => { (listeners2[name] ||= []).push(cb); }};
  const hypothetical = {classification:'HYPOTHETICAL_BACKTEST', broker_outcome:false, source_identity:'USER_CSV_UNVERIFIED',
    verification:'NOT_AUTHENTICATED', account_context:'UNKNOWN', recorded_at:1767225600, asset_claim:'EUR/USD', market_type_claim:'OTC',
    period_seconds:60, fold_index:0, correct:3, incorrect:2, draw:1};
  let category = 'HYPOTHETICAL_BACKTEST';
  const ctx2 = {document:doc2, AbortController, Date, Number, setTimeout:()=>1, clearTimeout:()=>{}, setInterval:()=>{},
    fetch: async url => url.startsWith('/api/dashboard/outcomes') ? {ok:true, json:async()=>({enabled:true,
      outcomes: category === 'HYPOTHETICAL_BACKTEST' ? [hypothetical, {...hypothetical, classification:'VERIFIED_BROKER_OUTCOME'}] : [hypothetical]})}
      : {ok:true,json:async()=>({enabled:false, observations:[]})}};
  vm.runInNewContext(fs.readFileSync(__dirname + '/history.js', 'utf8'), ctx2);
  await tick();
  assert.equal(outList.children.length, 1); assert.match(outList.children[0].textContent, /HYPOTHETICAL only/);
  account.value = 'REAL'; accountChange.change(); await tick();
  assert.equal(outList.children.length, 0); // UNKNOWN records cannot appear as REAL.
  hypothetical.account_context = 'REAL'; accountChange.change(); await tick();
  assert.equal(outList.children.length, 0); // OTC cannot appear in a claimed REAL context even if forged.
  hypothetical.market_type_claim = 'NORMAL'; accountChange.change(); await tick();
  assert.equal(outList.children.length, 1);
  hypothetical.account_context = 'UNKNOWN'; hypothetical.market_type_claim = 'OTC';
  account.value = 'UNKNOWN'; accountChange.change(); await tick();
  category = filter.value = 'VERIFIED_BROKER_OUTCOME'; change.change(); await tick();
  assert.equal(outList.children.length, 0); assert.match(outStatus.textContent, /No records/);
  doc2.hidden = true; listeners2.visibilitychange.forEach(fn => fn());
  assert.equal(outList.children.length, 0); assert.match(outStatus.textContent, /hidden/);
  const earlyStatus = {textContent:''};
  const earlyList = {children:[], replaceChildren(){this.children=[];}, append(x){this.children.push(x);}};
  const earlyChange = {};
  const earlyAccount = {value:'DEMO', addEventListener:(name, cb) => { earlyChange[name] = cb; }};
  const doc3 = {hidden:false, getElementById:id => ({'history-status':status, 'history-list':list, 'early-status':earlyStatus,
    'early-list':earlyList, 'early-account':earlyAccount})[id] || null, createElement:()=>({textContent:''}), addEventListener:()=>{}};
  const item = {account_context_claim:'DEMO', market_type_claim:'NORMAL', classification:'HYPOTHETICAL_UNVERIFIED_IMPORT',
    state:'EXPERIMENTAL_RESEARCH_ONLY', decision:'BLOCK', probability:null, category:'Early Bullish',
    prediction_at:'2026-01-01T00:00:00Z', asset_claim:'EUR/USD', period_seconds:60, horizon_seconds:300,
    lifecycle:{classification:'HISTORICAL_UNVERIFIED_REPLAY', status:'EXPIRED'}};
  const ctx3 = {document:doc3, AbortController, Date, Number, setTimeout:()=>1, clearTimeout:()=>{}, setInterval:()=>{},
    fetch:async url => url.startsWith('/api/dashboard/early-history') ? {ok:true,json:async()=>({enabled:true,hypotheses:[item, {...item, market_type_claim:'OTC'}]})}
      : {ok:true,json:async()=>({enabled:false,observations:[]})}};
  vm.runInNewContext(fs.readFileSync(__dirname + '/history.js', 'utf8'), ctx3);
  await tick(); assert.equal(earlyList.children.length, 1); assert.match(earlyList.children[0].textContent, /NOT a live signal/);
  assert.match(earlyList.children[0].textContent, /historical lifecycle EXPIRED/);
  earlyAccount.value='REAL'; earlyChange.change(); await tick(); assert.equal(earlyList.children.length, 0);
  const makeList = () => ({children:[], replaceChildren(){this.children=[];}, append(x){this.children.push(x);}});
  const mtfList = makeList(), patternList = makeList(), zoneList = makeList(), mtfStatus = {textContent:''}, patternStatus = {textContent:''}, zoneStatus = {textContent:''};
  const changes = {}, mtfAccount = {value:'DEMO', addEventListener:(_,fn)=>{changes.mtf=fn;}},
    patternAccount = {value:'DEMO', addEventListener:(_,fn)=>{changes.pattern=fn;}},
    zoneAccount = {value:'DEMO', addEventListener:(_,fn)=>{changes.zone=fn;}};
  const events = {};
  const doc4 = {hidden:false, getElementById:id => ({'history-status':status,'history-list':list,
    'mtf-status':mtfStatus,'mtf-list':mtfList,'mtf-account':mtfAccount,
    'pattern-status':patternStatus,'pattern-list':patternList,'pattern-account':patternAccount,
    'zone-status':zoneStatus,'zone-list':zoneList,'zone-account':zoneAccount})[id] || null,
    createElement:()=>({textContent:''}), addEventListener:(name,fn)=>{(events[name] ||= []).push(fn);}};
  const m = {classification:'HISTORICAL_UNVERIFIED_RESEARCH', confirmation:'UNCONFIRMED', decision:'BLOCK', probability:null,
    status:'DISAGREE', evidence:{account_context_claim:'DEMO',market_type_claim:'NORMAL',asset_claim:'EUR/USD',as_of:'2026-01-01T00:05:00Z'}};
  const p = {account_context_claim:'DEMO',market_type_claim:'NORMAL',asset_claim:'EUR/USD',name:'<shape>',
    classification:'HISTORICAL_UNVERIFIED_SHAPE_LIFECYCLE',confirmation:'UNCONFIRMED',decision:'BLOCK',status:'EXPIRED'};
  const zone = {account_context_claim:'DEMO',market_type_claim:'NORMAL',asset_claim:'EUR/USD',kind:'SUPPLY_PROXY',strength:2,
    classification:'HISTORICAL_UNVERIFIED_PIVOT_ZONE',confirmation:'UNCONFIRMED',decision:'BLOCK',status:'INVALIDATED'};
  const episode = {account_context_claim:'DEMO',market_type_claim:'NORMAL',asset_claim:'EUR/USD',
    classification:'HISTORICAL_UNVERIFIED_MTF_DISAGREEMENT',confirmation:'UNCONFIRMED',decision:'BLOCK',status:'INVALIDATED'};
  const ctx4 = {document:doc4, AbortController, Date, Number, setTimeout:()=>1, clearTimeout:()=>{}, setInterval:()=>{},
    fetch:async url => url.startsWith('/api/dashboard/mtf-history') ? {ok:true,json:async()=>({enabled:true,snapshots:[m,{...m,decision:'CALL'}, {...m,evidence:{...m.evidence,market_type_claim:'OTC'}}],disagreements:[episode,{...episode,decision:'CALL'}]})} :
      url.startsWith('/api/dashboard/pattern-history') ? {ok:true,json:async()=>({enabled:true,patterns:[p,{...p,market_type_claim:'OTC'}, {...p,decision:'CALL'}]})} :
      url.startsWith('/api/dashboard/zone-history') ? {ok:true,json:async()=>({enabled:true,zones:[zone,{...zone,market_type_claim:'OTC'}, {...zone,decision:'CALL'}]})} :
      {ok:true,json:async()=>({enabled:false,observations:[]})}};
  vm.runInNewContext(fs.readFileSync(__dirname + '/history.js','utf8'),ctx4); await tick();
  assert.equal(mtfList.children.length,2); assert.match(mtfList.children[0].textContent,/DISAGREE/);
  assert.match(mtfList.children[1].textContent,/DISAGREEMENT.*INVALIDATED/);
  assert.equal(patternList.children.length,1); assert.match(patternList.children[0].textContent,/<shape>/);
  assert.equal(zoneList.children.length,1); assert.match(zoneList.children[0].textContent,/SUPPLY_PROXY.*heuristic strength 2/);
  mtfAccount.value='REAL'; changes.mtf(); patternAccount.value='REAL'; changes.pattern(); zoneAccount.value='REAL'; changes.zone(); await tick();
  assert.equal(mtfList.children.length,0); assert.equal(patternList.children.length,0); assert.equal(zoneList.children.length,0);
  doc4.hidden=true; events.visibilitychange.forEach(fn=>fn());
  assert.match(mtfStatus.textContent,/hidden/); assert.match(patternStatus.textContent,/hidden/); assert.match(zoneStatus.textContent,/hidden/);
  const screenList = makeList(), screenStatus = {textContent:''}, screenListeners = {};
  const doc5 = {hidden:false, getElementById:id => ({'history-status':status, 'history-list':list,
    'screen-history-status':screenStatus, 'screen-history-list':screenList})[id] || null,
    createElement:()=>({textContent:''}), addEventListener:(name, fn)=>{(screenListeners[name] ||= []).push(fn);}};
  const validScreenEvent = {at:1767225600, asset_claim:'EUR/USD', market_type_claim:'NORMAL', account_context:'UNKNOWN',
    state:'UNANCHORED', reason:'DELIVERY_GAP', classification:'UNVERIFIED_DIAGNOSTIC', decision:'BLOCK'};
  let screenRecordingStatus = 'ENABLED';
  const ctx5 = {document:doc5, AbortController, Date, Number, setTimeout:()=>1, clearTimeout:()=>{}, setInterval:()=>{},
    fetch:async url=>url === '/api/dashboard/screen-history' ? {ok:true,json:async()=>({enabled:true,recording_status:screenRecordingStatus,account_context:'UNKNOWN',
      events:[validScreenEvent,{...validScreenEvent, account_context:'REAL'}, {...validScreenEvent, market_type_claim:'OTC'},
        {...validScreenEvent, reason:'<script>'}, {...validScreenEvent, decision:'CALL'}]})}
      : {ok:true,json:async()=>({enabled:false,observations:[]})}};
  vm.runInNewContext(fs.readFileSync(__dirname+'/history.js','utf8'),ctx5); await tick();
  assert.equal(screenList.children.length,1); assert.match(screenList.children[0].textContent,/DELIVERY_GAP.*UNKNOWN account.*BLOCK/);
  doc5.hidden=true; screenListeners.visibilitychange.forEach(fn=>fn());
  assert.equal(screenList.children.length,0); assert.match(screenStatus.textContent,/hidden/);
  screenRecordingStatus = 'ERROR'; doc5.hidden=false; screenListeners.visibilitychange.forEach(fn=>fn()); await tick();
  assert.match(screenStatus.textContent,/recording error/);
  console.log('History controlled tests passed: disabled, records, safe text, background, offline, outcomes, screen, pattern and multi-timeframe scope/forgery.');
})().catch(err => { console.error(err); process.exitCode = 1; });
