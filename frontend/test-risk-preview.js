'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
(async () => {
  const values = {account:'DEMO', asset:'EUR/USD', calendar:'', before:'30', after:'10', balance:'1000', percent:'1',
    max:'2', unit:'0.25', loss:'0', 'loss-limit':'100', streak:'0', 'streak-limit':'3', cooldown:'0'};
  const fields = Object.fromEntries(Object.entries(values).map(([k,v]) => ['risk-'+k, {value:v}]));
  const handlers = {}, docHandlers = {};
  const form = {addEventListener:(name, fn) => handlers[name] = fn};
  const status = {textContent:''};
  const list = {children:[], replaceChildren(){this.children=[];}, append(node){this.children.push(node);}};
  Object.assign(fields, {'risk-form':form, 'risk-status':status, 'risk-result':list});
  const document = {hidden:false, getElementById:id => fields[id], createElement:() => ({textContent:''}),
    addEventListener:(name, fn) => docHandlers[name] = fn};
  let output = {decision:'WAIT', account_context:'DEMO', market_type_claim:'NORMAL', asset_claim:'EUR/USD',
    classification:'USER_CLAIM_UNVERIFIED', news_coverage:'UNKNOWN', news_status:'NEWS_DATA_UNAVAILABLE', risk_reasons:[],
    position_calculator:{risk_budget:'10', max_units_floor:'40'}};
  let resolveFetch, calls = 0;
  const context = {document, AbortController, Number, JSON, setTimeout:()=>1, clearTimeout:()=>{},
    fetch:async () => {calls++; return resolveFetch ? new Promise(resolve => resolveFetch.resolve = resolve) : {ok:true,json:async()=>({risk_preview:output})};}};
  vm.runInNewContext(fs.readFileSync(__dirname + '/risk-preview.js', 'utf8'), context);
  const tick = () => new Promise(resolve => setImmediate(resolve));
  handlers.submit({preventDefault(){}}); await tick();
  assert.match(status.textContent, /NEWS DATA UNAVAILABLE/); assert.match(list.children[0].textContent, /maximum units 40/);
  output = {...output, decision:'VALIDATED'}; handlers.submit({preventDefault(){}}); await tick();
  assert.match(status.textContent, /unavailable/); assert.equal(list.children.length, 0);
  output = {...output, decision:'WAIT'};
  resolveFetch = {}; handlers.submit({preventDefault(){}}); await tick();
  fields['risk-account'].value = 'REAL'; handlers.input();
  resolveFetch.resolve({ok:true,json:async()=>({risk_preview:output})}); await tick();
  assert.equal(list.children.length, 0); assert.match(status.textContent, /cleared/);
  resolveFetch = null; fields['risk-account'].value = '';
  handlers.submit({preventDefault(){}}); await tick(); assert.equal(calls, 3);
  document.hidden = true; docHandlers.visibilitychange(); assert.match(status.textContent, /background/);
  console.log('Risk preview controlled tests passed: unverified news, WAIT, account switch and stale response.');
})().catch(e => {console.error(e); process.exitCode = 1;});
