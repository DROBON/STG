'use strict';
// Controlled tests only; not evidence of device or live data.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
(async () => {
  const status = {textContent: ''};
  const list = {children: [], replaceChildren() { this.children = []; }, append(child) { this.children.push(child); }};
  const listeners = {};
  const document = {hidden: false, getElementById: id => id === 'history-status' ? status : list,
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
  console.log('History controlled tests passed: disabled, records, text escaping, background, offline.');
})().catch(err => { console.error(err); process.exitCode = 1; });
