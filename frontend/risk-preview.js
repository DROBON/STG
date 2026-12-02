(() => {
  'use strict';
  const form = document.getElementById('risk-form');
  const status = document.getElementById('risk-status');
  const list = document.getElementById('risk-result');
  let version = 0, active = null;
  function clear(message) { list.replaceChildren(); status.textContent = message; }
  function invalidate(message) { version++; if (active) active.abort(); active = null; clear(message); }
  form.addEventListener('input', () => invalidate('Inputs changed; preview cleared.'));
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) invalidate('Preview cleared while dashboard is in background.');
  });
  form.addEventListener('submit', async e => {
    e.preventDefault();
    invalidate('Checking unverified manual inputs locally…');
    const captured = version, controller = new AbortController(); active = controller;
    const timer = setTimeout(() => controller.abort(), 10000);
    const val = name => document.getElementById('risk-' + name).value;
    try {
      const account = val('account'), asset = val('asset');
      const payload = {account_context:account, market_type:'NORMAL', asset, calendar_csv:val('calendar'),
        before_minutes:Number(val('before')), after_minutes:Number(val('after')), balance:val('balance'),
        risk_percent:val('percent'), max_risk_percent:val('max'), loss_per_unit:val('unit'),
        daily_loss:val('loss'), daily_loss_limit:val('loss-limit'), consecutive_losses:Number(val('streak')),
        loss_limit:Number(val('streak-limit')), cooldown_remaining_minutes:Number(val('cooldown'))};
      if (!['DEMO','REAL'].includes(account) || !/^[A-Z]{3}\/[A-Z]{3}$/.test(asset)) throw new Error('invalid');
      for (const key of ['before','after','streak','streak-limit','cooldown']) if (!/^\d+$/.test(val(key))) throw new Error('invalid');
      const response = await fetch('/api/dashboard/risk-preview', {method:'POST', credentials:'same-origin', cache:'no-store',
        signal:controller.signal, headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
      if (!response.ok) throw new Error('unavailable');
      const result = (await response.json()).risk_preview;
      if (document.hidden || captured !== version) return;
      const allowed = ['MAX_RISK_EXCEEDED','DAILY_LOSS_LIMIT','LOSS_STREAK_LIMIT','COOLDOWN_ACTIVE','MANUAL_HIGH_IMPACT_EVENT'];
      if (!result || !['WAIT','BLOCK'].includes(result.decision) || result.account_context !== account ||
          result.market_type_claim !== 'NORMAL' || result.asset_claim !== asset || result.classification !== 'USER_CLAIM_UNVERIFIED' ||
          result.news_coverage !== 'UNKNOWN' || !['NEWS_DATA_UNAVAILABLE','MANUAL_EVENT_RISK'].includes(result.news_status) ||
          !Array.isArray(result.risk_reasons) || result.risk_reasons.some(x => !allowed.includes(x)) ||
          !result.position_calculator || ![result.position_calculator.risk_budget, result.position_calculator.max_units_floor].every(x => typeof x === 'string' && /^[0-9.eE+-]{1,40}$/.test(x))) throw new Error('invalid response');
      const row = document.createElement('li');
      row.textContent = `Risk budget ${result.position_calculator.risk_budget}; maximum units ${result.position_calculator.max_units_floor}. Based only on your assumed loss per unit; excludes fees, spread and slippage.`;
      list.replaceChildren(); list.append(row);
      status.textContent = `${account} claim · ${result.decision} · ${result.news_status.replace(/_/g,' ')} · ${result.risk_reasons.join(', ') || 'No manual limit triggered; not trading approval'}. News coverage and account/source are unverified; live signal WAIT.`;
    } catch (_) {
      if (!document.hidden && captured === version) clear('Risk preview unavailable: check all inputs and manual CSV. Live signal WAIT.');
    } finally { clearTimeout(timer); if (captured === version) active = null; }
  });
})();
