'use strict';
// Synthetic fixtures test behavior only; they are not live market data.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
(async () => {
  const form = {addEventListener: (_, fn) => { form.submit = fn; }};
  const status = {textContent:''};
  const list = {children:[], replaceChildren() { this.children = []; }, append(x) { this.children.push(x); }};
  const file = {size:10, text:async () => 'datetime,open,high,low,close\n'};
  const market = {value:'NORMAL', addEventListener: (_, fn) => { market.change = fn; }};
  const elements = {'replay-form':form, 'replay-status':status, 'replay-cycles':list, 'replay-market':market,
    'replay-asset':{value:'EUR/USD'}, 'replay-period':{value:'60'}, 'replay-file':{files:[file]}};
  const handlers = {};
  const document = {hidden:false, getElementById:id => elements[id], createElement:() => ({textContent:''}),
    addEventListener:(name, cb) => {handlers[name] = cb;}};
  let next = {ok:true, json:async () => ({research:{signal:'BLOCK', source_status:'UNVERIFIED_IMPORT', market_type_claim:'NORMAL', engine_id:'REAL_RESEARCH', counts:{ANALYZED:1,MISSED:0,INCOMPLETE:0,INVALID:0},
    cycles:[{timestamp:'2026-01-01T00:00:00Z',cycle:'ANALYZED',reason:'MARKET_NOT_VERIFIED', microstructure:{direction:'BULLISH', body:'0.1',upper_wick:'0.2',lower_wick:'0.3'}, patterns:[{name:'<img>'}], causal_context:{status:'AVAILABLE_UNVERIFIED', range_regime:'MIXED', zones:[{}], events:[{kind:'<event>'}]}}]}})};
  const ctx = {document, AbortController, Number, JSON, setTimeout:() => 1, clearTimeout:() => {}, fetch:async () => next};
  vm.runInNewContext(fs.readFileSync(__dirname + '/candle-replay.js','utf8'), ctx);
  const tick = () => new Promise(resolve => setImmediate(resolve));
  form.submit({preventDefault(){}}); await tick();
  assert.match(status.textContent, /UNVERIFIED HISTORICAL IMPORT · BLOCK/);
  assert.match(list.children[0].textContent, /<img>/); // rendered only as text
  assert.match(list.children[0].textContent, /unconfirmed events: <event>/);
  assert.match(list.children[0].textContent, /zones 1/);
  market.value = 'OTC'; market.change();
  assert.equal(list.children.length, 0);
  form.submit({preventDefault(){}}); await tick(); // Reject response from the NORMAL engine for an OTC selection.
  assert.match(status.textContent, /Import failed/);
  next = {ok:true, json:async () => ({research:{signal:'BLOCK', source_status:'UNVERIFIED_IMPORT', market_type_claim:'OTC', engine_id:'OTC_RESEARCH', outcome_history_status:'ERROR', counts:{ANALYZED:1,MISSED:0,INCOMPLETE:0,INVALID:0}, walk_forward_research:{status:'PARTITION_ONLY', folds:[{}]}, candle_walk_forward:{status:'EXPERIMENTAL_UNVERIFIED', folds:[{}]}, cycles:[]}})};
  form.submit({preventDefault(){}}); await tick();
  assert.match(status.textContent, /OTC_RESEARCH/);
  assert.match(status.textContent, /Research partitions 1; experimental candle-only walk-forward folds 1/);
  assert.match(status.textContent, /Hypothetical outcomes on unverified data/);
  assert.match(status.textContent, /Research outcome history could not be saved/);
  document.hidden = true; handlers.visibilitychange();
  assert.equal(list.children.length, 0);
  document.hidden = false;
  next = {ok:false}; form.submit({preventDefault(){}}); await tick();
  assert.match(status.textContent, /Import failed/);
  next = {ok:true, json:async () => ({research:{signal:'CALL',source_status:'LIVE',cycles:[],counts:{}}})};
  form.submit({preventDefault(){}}); await tick();
  assert.match(status.textContent, /Import failed/);
  console.log('Candle replay controlled tests passed: import, BLOCK, safe text, background, offline, live-result rejection.');
})().catch(err => { console.error(err); process.exitCode = 1; });
