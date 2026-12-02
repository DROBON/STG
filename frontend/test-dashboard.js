'use strict';
// Controlled frontend regression tests, not evidence of device or live-feed behavior.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {execFileSync} = require('node:child_process');

(async () => {
  const ids = ['connection','bridge','scanner','screen-status','pair','market-type','detection','observed','market-note','feed','price','signal','reason','updated','gate-status','gate-list'];
  const gateIds = ['TARGET_APP_CHART','PAIR_VERIFIED','TIMEFRAME_VERIFIED','MARKET_CLASSIFICATION','ENGINE_MATCH','SOURCE_QUALITY',
    'DATA_FRESHNESS','SCREEN_CURRENT','EXTRACTION_QUALITY','CANDLE_INTEGRITY','MISSING_DATA','SOURCE_SCREEN_CONFLICT',
    'PATTERN_EVIDENCE','PATTERN_CONFIRMATION','STRUCTURE','REGIME','SUPPORT_RESISTANCE_RISK','REJECTION_BREAKOUT',
    'DIRECTIONAL_CONFLICT','OPPOSING_ZONE_RISK','ENTRY_TIMING','SIGNAL_FRESHNESS','FINAL_RESCAN',
    'FINAL_PRICE_CANDLE_REVALIDATION','INVALIDATION','EXPIRY_TIMEFRAME','OTC_CALIBRATION','MODEL_ANALYSIS_REVISION'];
  const fullReport = () => ({decision:'WAIT', gates:gateIds.map(id => ({id, status:'UNKNOWN', critical:true})), blocking_gates:[...gateIds]});
  const elements = Object.fromEntries(ids.map(id => [id, {
    textContent: '', innerHTML: '',
    classList: { items: new Set(), add(name) { this.items.add(name); }, remove(name) { this.items.delete(name); } }
  }]));
  const listeners = {};
  const document = {hidden: false, getElementById: id => elements[id], addEventListener: (name, cb) => { listeners[name] = cb; }};
  let next;
  let interval;
  const ctx = {document, AbortController, Date,
    setTimeout: () => 1, clearTimeout: () => {}, setInterval: cb => { interval = cb; },
    fetch: async () => { if (next instanceof Error) throw next; return next; }};
  function response(status) { return {ok: true, status: 200, json: async () => ({status})}; }
  const tick = () => new Promise(resolve => setImmediate(resolve));
  const observation = {detection: {asset: 'EUR/USD', market_type: 'NORMAL', status: 'UNVERIFIED', observed_at: '2026-01-01T00:00:00Z'},
    scanner: {status: 'HEADER_OBSERVED_UNVERIFIED'}, reason: 'NO VERIFIED BROKER PRICE OR LIVE FEED', signal: 'CALL'};
  next = response({...observation, gate_evaluation:{decision:'WAIT', blocking_gates:['TARGET_APP_CHART', 'FINAL_RESCAN']}, decision_lifecycle:{state:'EXPIRED'}});
  vm.runInNewContext(fs.readFileSync(__dirname + '/dashboard.js', 'utf8'), ctx);
  await tick();
  assert.equal(elements.pair.textContent, 'EUR/USD');
  assert.equal(elements.detection.textContent, 'UNVERIFIED');
  assert.equal(elements.scanner.textContent, 'HEADER OBSERVED UNVERIFIED');
  assert.equal(elements.signal.textContent, 'WAIT'); // Reject even a malformed CALL from the server.
  assert.doesNotMatch(elements.reason.textContent, /critical gates blocking/); // Incomplete inventory cannot be counted.
  assert.match(elements['gate-status'].textContent, /অবৈধ/);
  assert.match(elements.reason.textContent, /WAIT decision: EXPIRED/);

  next = response({...observation, gate_evaluation:fullReport(), screen_diagnostic:{classification:'CLIENT_CLAIM', decision:'WAIT',
    geometry_status:'PARTIAL', candidates:2, frame_id:12}});
  interval(); await tick();
  assert.equal(elements['screen-status'].textContent, 'PARTIAL · UNVERIFIED');
  assert.match(elements.reason.textContent, /28 critical gates blocking/);
  assert.match(elements['gate-list'].textContent, /TIMEFRAME_VERIFIED/);
  assert.match(elements['gate-list'].textContent, /FINAL_RESCAN/);
  assert.equal(elements['gate-list'].textContent.split('\n').length, 28);
  assert.equal(elements.signal.textContent, 'WAIT');

  // Feed the real backend's synthetic no-observation status through the UI.
  const actual = JSON.parse(execFileSync('python3', ['-c',
    'import json; from backend.local_bridge import State; print(json.dumps(State().status()))'],
    {cwd:__dirname + '/..', encoding:'utf8'}));
  next = response(actual);
  interval(); await tick();
  assert.match(elements.reason.textContent, /28 critical gates blocking/);
  assert.equal(elements['gate-list'].textContent.split('\n').length, 28);
  assert.equal(elements.signal.textContent, 'WAIT');
  assert.equal(elements['screen-status'].textContent, 'UNAVAILABLE');

  const forged = fullReport(); forged.gates[0] = {...forged.gates[1]};
  next = response({...observation, gate_evaluation:forged});
  interval(); await tick();
  assert.match(elements['gate-status'].textContent, /অবৈধ/);
  assert.doesNotMatch(elements['gate-list'].textContent, /FINAL_RESCAN/);
  assert.equal(elements.signal.textContent, 'WAIT');

  next = response({...observation, gate_evaluation:fullReport(), screen_diagnostic:{classification:'VERIFIED', decision:'WAIT',
    geometry_status:'PARTIAL', candidates:2, frame_id:12}});
  interval(); await tick();
  assert.equal(elements['screen-status'].textContent, 'UNAVAILABLE');
  next = response({...observation, gate_evaluation:fullReport(), screen_diagnostic:{classification:'CLIENT_CLAIM', decision:'WAIT',
    geometry_status:'PARTIAL', candidates:0, frame_id:12}});
  interval(); await tick();
  assert.equal(elements['screen-status'].textContent, 'UNAVAILABLE');

  const inconsistent = fullReport(); inconsistent.blocking_gates.pop();
  next = response({...observation, gate_evaluation:inconsistent});
  interval(); await tick();
  assert.match(elements['gate-status'].textContent, /অবৈধ/);
  const fakePass = fullReport(); fakePass.gates.forEach(g => { g.status = 'PASS'; }); fakePass.blocking_gates = [];
  next = response({...observation, gate_evaluation:fakePass});
  interval(); await tick();
  assert.match(elements['gate-status'].textContent, /সিগন্যাল WAIT/);
  assert.match(elements['gate-list'].textContent, /অনুমোদন নয়/);
  assert.equal(elements.signal.textContent, 'WAIT');

  next = response({detection: {asset: 'EUR/USD', market_type: 'NORMAL', status: 'STALE'}, reason: 'STALE'});
  interval(); await tick();
  assert.equal(elements.pair.textContent, 'Market unknown');
  assert.equal(elements.detection.textContent, 'STALE');
  assert.equal(elements.signal.textContent, 'WAIT');

  next = response({...observation, detection: {...observation.detection, asset: 'GBP/USD'}});
  interval(); await tick();
  assert.equal(elements.pair.textContent, 'GBP/USD');
  next = new Error('offline');
  interval(); await tick();
  assert.equal(elements.bridge.textContent, 'OFFLINE');
  assert.equal(elements.scanner.textContent, 'UNAVAILABLE');
  assert.equal(elements['screen-status'].textContent, 'UNAVAILABLE');
  assert.equal(elements.pair.textContent, 'Market unknown');
  assert.equal(elements.signal.textContent, 'WAIT');
  assert.doesNotMatch(elements['gate-list'].textContent, /FINAL_RESCAN/);

  next = response(observation);
  interval(); await tick();
  let finishOld;
  next = new Promise(resolve => { finishOld = resolve; });
  interval();
  document.hidden = true; listeners.visibilitychange();
  assert.equal(elements.pair.textContent, 'Market unknown');
  document.hidden = false; listeners.visibilitychange();
  next = response({...observation, detection: {...observation.detection, asset: 'GBP/USD'}});
  finishOld(response(observation));
  await tick(); await tick();
  assert.equal(elements.pair.textContent, 'GBP/USD'); // Old response after backgrounding is ignored.
  assert.equal(elements.signal.textContent, 'WAIT');
  console.log('Dashboard controlled tests passed: switch, WAIT, stale, offline, background and response race.');
})().catch(err => { console.error(err); process.exitCode = 1; });
