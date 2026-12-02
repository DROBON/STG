'use strict';
// Controlled frontend regression tests, not evidence of device or live-feed behavior.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

(async () => {
  const ids = ['connection','bridge','scanner','pair','market-type','detection','observed','market-note','feed','price','signal','reason','updated'];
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
  assert.match(elements.reason.textContent, /2 critical gates blocking \(evidence check only\)/);
  assert.match(elements.reason.textContent, /WAIT decision: EXPIRED/);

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
  assert.equal(elements.pair.textContent, 'Market unknown');
  assert.equal(elements.signal.textContent, 'WAIT');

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
