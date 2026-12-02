'use strict';
// Synthetic fixtures test behavior only; they are not live market data.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
(async () => {
  const form = {addEventListener: (_, fn) => { form.submit = fn; }};
  const status = {textContent:''};
  const list = {children:[], replaceChildren() { this.children = []; }, append(x) { this.children.push(x); }};
  const file = {size:10, text:async () => 'datetime,open,high,low,close\n', arrayBuffer:async () => new TextEncoder().encode('datetime,open,high,low,close\n')};
  const market = {value:'NORMAL', addEventListener: (_, fn) => { market.change = fn; }};
  const account = {value:'DEMO', addEventListener: (_, fn) => { account.change = fn; }};
  const input = value => ({value, addEventListener:(_, fn) => {}});
  const previewButton = {addEventListener: (_, fn) => { previewButton.click = fn; }};
  const elements = {'replay-preview':previewButton, 'replay-account':account, 'replay-form':form, 'replay-status':status, 'replay-cycles':list, 'replay-market':market,
    'replay-asset':input('EUR/USD'), 'replay-period':input('60'), 'replay-horizon':input('300'), 'replay-file':{files:[file], addEventListener:()=>{}},
    'replay-context-file':{files:[], addEventListener:()=>{}}, 'replay-context-period':input('300')};
  const handlers = {};
  const document = {hidden:false, getElementById:id => elements[id], createElement:() => ({textContent:''}),
    addEventListener:(name, cb) => {handlers[name] = cb;}};
  let next = {ok:true, json:async () => ({research:{signal:'BLOCK', source_status:'UNVERIFIED_IMPORT', market_type_claim:'NORMAL', asset_claim:'EUR/USD', timeframe_seconds:60, account_context:'DEMO', account_verification:'USER_CLAIM_UNVERIFIED', engine_id:'REAL_RESEARCH', counts:{ANALYZED:1,MISSED:0,INCOMPLETE:0,INVALID:0},
    cycles:[{timestamp:'2026-01-01T00:00:00Z',cycle:'ANALYZED',reason:'MARKET_NOT_VERIFIED', microstructure:{direction:'BULLISH', body:'0.1',upper_wick:'0.2',lower_wick:'0.3'}, patterns:[{name:'<img>'}], chart_pattern_shapes:[{name:'DOUBLE_TOP_SHAPE', classification:'UNVERIFIED_HISTORICAL_SHAPE', confirmation:'UNCONFIRMED', directional_signal:false}, {name:'FORGED_DIRECTION', classification:'UNVERIFIED_HISTORICAL_SHAPE', confirmation:'UNCONFIRMED', directional_signal:true}], causal_context:{status:'AVAILABLE_UNVERIFIED', range_regime:'MIXED', zones:[{}], events:[{kind:'<event>'}]}}]}})};
  const ctx = {document, AbortController, TextDecoder, Uint8Array, btoa:s => Buffer.from(s, 'binary').toString('base64'), Number, JSON, setTimeout:() => 1, clearTimeout:() => {}, fetch:async () => next};
  const initial = next.json;
  next.json = async () => {
    const result = await initial();
    const hypothesis = {account_context_claim:'DEMO', market_type_claim:'NORMAL', asset_claim:'EUR/USD', period_seconds_claim:60,
      classification:'HISTORICAL_UNVERIFIED_DIRECTIONAL_HYPOTHESIS', confirmation:'UNCONFIRMED', probability:null, decision:'BLOCK',
      status:'UNRESOLVED', name:'<shape>', side:'UP', events:[{state:'CREATED'},{state:'FOLLOW_THROUGH_HYPOTHESIS'}]};
    result.research.directional_pattern_hypotheses = [hypothesis, {...hypothesis, name:'FORGED_CALL', decision:'CALL'},
      {...hypothesis, name:'WRONG_ACCOUNT', account_context_claim:'REAL'}, {...hypothesis, name:'FORGED_EVENT', events:[{state:'CONFIRMED'}]}];
    result.research.cycles[0].context_hypotheses = {classification:'HISTORICAL_UNVERIFIED_RESEARCH', decision:'BLOCK', probability:null,
      multi_timeframe:{classification:'HISTORICAL_UNVERIFIED_RESEARCH',confirmation:'UNCONFIRMED',decision:'BLOCK',probability:null,status:'DISAGREE'},
      hints:[{category:'MOMENTUM_SHIFT', confirmation:'UNCONFIRMED', decision:'BLOCK', probability:null, classification:'HISTORICAL_UNVERIFIED_HYPOTHESIS'},
             {category:'FORGED_SIGNAL', confirmation:'UNCONFIRMED', decision:'CALL', probability:null, classification:'HISTORICAL_UNVERIFIED_HYPOTHESIS'}]};
    return result;
  };
  vm.runInNewContext(fs.readFileSync(__dirname + '/candle-replay.js','utf8'), ctx);
  const tick = () => new Promise(resolve => setImmediate(resolve));
  const saved = next;
  next = {ok:true, json:async()=>({preview:{provider_id:'local-csv-v1',source_kind:'USER_CSV_UNVERIFIED',eligibility:'BLOCKED',decision:'BLOCK',state:'REJECTED',source_reference:'sha256:example',candle_count:0,scope:{asset:'EUR/USD',market_type:'NORMAL',period_seconds:60,account_context_claim:'DEMO'},issues:[{row:2,code:'<invalid>'}]}})};
  previewButton.click(); await tick();
  assert.match(status.textContent, /CSV REJECTED/);
  assert.equal(list.children[0].textContent, 'Row 2: <invalid>');
  next = {ok:false,status:422,json:async()=>({previews:[{issues:[{row:3,code:'MISSING_INTERVAL'}]}]})};
  form.submit({preventDefault(){}}); await tick();
  assert.match(status.textContent, /Strict import rejected/);
  assert.match(list.children[0].textContent, /MISSING_INTERVAL/);
  next = saved;
  form.submit({preventDefault(){}}); await tick();
  assert.match(status.textContent, /UNVERIFIED HISTORICAL IMPORT · BLOCK/);
  assert.match(list.children[0].textContent, /<img>/); // rendered only as text
  assert.match(list.children[0].textContent, /unconfirmed events: <event>/);
  assert.match(list.children[0].textContent, /zones 1/);
  assert.match(list.children[0].textContent, /unconfirmed chart shapes: DOUBLE_TOP_SHAPE/);
  assert.doesNotMatch(list.children[0].textContent, /FORGED_DIRECTION/);
  assert.match(list.children[0].textContent, /historical hypotheses: MOMENTUM_SHIFT/);
  assert.match(list.children[0].textContent, /unconfirmed multi-timeframe candle-body context: DISAGREE/);
  assert.doesNotMatch(list.children[0].textContent, /FORGED_SIGNAL/);
  assert.match(list.children[1].textContent, /OFFLINE DIRECTIONAL HYPOTHESIS · <shape> · CREATED → FOLLOW_THROUGH_HYPOTHESIS/);
  assert.match(list.children[1].textContent, /unconfirmed; not a signal/);
  assert.doesNotMatch(list.children.map(x => x.textContent).join(' '), /FORGED_CALL|WRONG_ACCOUNT|FORGED_EVENT/);
  elements['replay-context-file'].files = [file];
  let sent;
  ctx.fetch = async (_, options) => { sent = JSON.parse(options.body); return next; };
  form.submit({preventDefault(){}}); await tick();
  assert.equal(sent.context_period_seconds, 300);
  assert.equal(sent.context_csv, await file.text());
  elements['replay-context-period'].value = '60';
  form.submit({preventDefault(){}}); await tick();
  assert.match(status.textContent, /Import failed/);
  elements['replay-context-file'].files = [];
  market.value = 'OTC'; market.change();
  assert.equal(list.children.length, 0);
  form.submit({preventDefault(){}}); await tick(); // Reject response from the NORMAL engine for an OTC selection.
  assert.match(status.textContent, /Import failed/);
  next = {ok:true, json:async () => ({research:{signal:'BLOCK', source_status:'UNVERIFIED_IMPORT', market_type_claim:'OTC', engine_id:'OTC_RESEARCH', outcome_history_status:'ERROR', counts:{ANALYZED:1,MISSED:0,INCOMPLETE:0,INVALID:0}, walk_forward_research:{status:'PARTITION_ONLY', folds:[{}]}, candle_walk_forward:{status:'EXPERIMENTAL_UNVERIFIED', folds:[{}]}, cycles:[]}})};
  form.submit({preventDefault(){}}); await tick();
  assert.match(status.textContent, /Import failed/);
  market.value = 'NORMAL'; market.change();
  next = {ok:true, json:async () => ({research:{signal:'BLOCK', source_status:'UNVERIFIED_IMPORT', market_type_claim:'NORMAL', asset_claim:'EUR/USD', timeframe_seconds:60, account_context:'DEMO', account_verification:'USER_CLAIM_UNVERIFIED', engine_id:'REAL_RESEARCH', outcome_history_status:'ERROR', counts:{ANALYZED:1,MISSED:0,INCOMPLETE:0,INVALID:0}, walk_forward_research:{status:'PARTITION_ONLY', folds:[{}]}, candle_walk_forward:{status:'EXPERIMENTAL_UNVERIFIED', folds:[{}]}, cycles:[]}})};
  form.submit({preventDefault(){}}); await tick();
  assert.match(status.textContent, /REAL_RESEARCH/);
  assert.match(status.textContent, /Research partitions 1; experimental candle-only walk-forward folds 1/);
  assert.match(status.textContent, /Hypothetical outcomes on unverified data/);
  assert.match(status.textContent, /Research outcome history could not be saved/);
  next = {ok:true, json:async()=>({research:{signal:'BLOCK', source_status:'UNVERIFIED_IMPORT', market_type_claim:'NORMAL',
    asset_claim:'EUR/USD', timeframe_seconds:60, account_context:'DEMO', account_verification:'USER_CLAIM_UNVERIFIED',
    engine_id:'REAL_RESEARCH', counts:{ANALYZED:1,MISSED:0,INCOMPLETE:0,INVALID:0}, cycles:[],
    early_research:{status:'EXPERIMENTAL_UNVERIFIED', probability:null, records:[{decision:'BLOCK', account_context_claim:'DEMO',
      market_type_claim:'NORMAL', asset_claim:'EUR/USD', period_seconds:60, horizon_seconds:300,
      prediction_at:'2026-01-01T00:00:00Z', probability:null, classification:'HYPOTHETICAL_UNVERIFIED_IMPORT',
      calibration_status:'INSUFFICIENT_VALIDATION', category:'Early Bullish', outcome:{classification:'HYPOTHETICAL_ONLY', result:'UNKNOWN'}}]}}})};
  form.submit({preventDefault(){}}); await tick();
  assert.match(list.children[0].textContent, /OFFLINE HYPOTHETICAL/);
  assert.match(list.children[0].textContent, /NOT a live warning/);
  account.value = 'REAL'; account.change();
  assert.equal(list.children.length, 0);
  form.submit({preventDefault(){}}); await tick();
  assert.match(status.textContent, /Import failed/); // DEMO response cannot cross into REAL context.
  account.value = ''; account.change();
  form.submit({preventDefault(){}}); await tick();
  assert.match(status.textContent, /Import failed/);
  account.value = 'DEMO'; account.change();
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
