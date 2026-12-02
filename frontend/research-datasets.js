(() => {
  'use strict';
  const el = id => document.getElementById(id);
  const account = el('dataset-account'), primary = el('dataset-primary'), secondary = el('dataset-secondary');
  const status = el('dataset-status'), externalStatus = el('external-status'), list = el('dataset-results');
  let generation = 0, controller = null;
  function invalidate(message) {
    generation++; if (controller) controller.abort(); controller = null;
    list.replaceChildren(); status.textContent = message;
  }
  function resetOptions(select, label) {
    select.replaceChildren(); const option = document.createElement('option'); option.value = ''; option.textContent = label; select.append(option);
  }
  for (const id of ['dataset-account','dataset-primary','dataset-secondary','replay-asset','replay-period']) {
    el(id).addEventListener('change', () => {
      invalidate('Selection changed · prior research cleared · live confirmation BLOCKED.');
      externalStatus.textContent = 'External research cleared · live confirmation BLOCKED.';
      if (id === 'dataset-account') { resetOptions(primary,'Choose dataset'); resetOptions(secondary,'None'); }
    });
  }
  document.addEventListener('visibilitychange', () => { if (document.hidden) {
    invalidate('Research cleared in background · live confirmation BLOCKED.');
    externalStatus.textContent = 'External research cleared in background.';
  }});
  async function request(url, body, destination, render) {
    if (controller) controller.abort();
    const version = ++generation, current = new AbortController(); controller = current;
    const timer = setTimeout(() => current.abort(), 15000);
    destination.textContent = 'Loading research locally…';
    try {
      const options = {credentials:'same-origin',cache:'no-store',signal:current.signal};
      if (body !== null) { options.method='POST'; options.headers={'Content-Type':'application/json'}; options.body=JSON.stringify(body); }
      const response = await fetch(url, options);
      if (!response.ok) throw new Error('unavailable');
      const data = await response.json();
      if (document.hidden || version !== generation) return;
      render(data);
    } catch (_) {
      if (!document.hidden && version === generation) destination.textContent = 'Research unavailable, invalid, corrupt or scope mismatch · live confirmation BLOCKED.';
    } finally { clearTimeout(timer); if (controller === current) controller = null; }
  }
  function renderReplay(report, expectedAccount, source) {
    if (!report || report.signal !== 'BLOCK' || !report.research_only || report.account_context !== expectedAccount ||
        report.source_status !== source || !report.adapter_provenance || report.adapter_provenance.eligibility !== 'BLOCKED' ||
        !report.counts || !Number.isInteger(report.counts.ANALYZED)) throw new Error('invalid research');
    list.replaceChildren();
    const item = document.createElement('li');
    item.textContent = `${source} · ${report.counts.ANALYZED} analyzed · ${report.adapter_provenance.source_reference} · ${report.adapter_provenance.calculation}. Historical research only; not broker-verified, not a signal.`;
    list.append(item);
    return report.counts.ANALYZED;
  }
  el('external-research').addEventListener('click', () => {
    const asset = el('replay-asset').value, period_seconds = Number(el('replay-period').value);
    if (!['EUR/USD','GBP/USD','USD/JPY','AUD/USD','USD/CAD','USD/CHF','NZD/USD','EUR/JPY'].includes(asset) || ![60,300,900].includes(period_seconds)) {
      externalStatus.textContent = 'Select a candidate and a 1, 5 or 15 minute timeframe · live confirmation BLOCKED.'; return;
    }
    request('/api/dashboard/external-research',{asset,period_seconds},externalStatus, data => {
      const p = data.preview;
      if (!p || p.provider_id !== 'twelvedata-v1' || p.source_kind !== 'EXTERNAL_PROVIDER_UNVERIFIED' || p.eligibility !== 'BLOCKED' || p.decision !== 'BLOCK' ||
          !p.scope || p.scope.account_context_claim !== 'UNKNOWN' || p.scope.asset !== asset || p.scope.period_seconds !== period_seconds) throw new Error('invalid provider');
      if (p.state !== 'VALIDATED') { list.replaceChildren(); externalStatus.textContent = `External research BLOCKED: ${String(p.error || p.state).slice(0,100)}. Check local key, provider availability and entitlement; no fallback.`; return; }
      const n = renderReplay(data.research,'UNKNOWN','EXTERNAL_PROVIDER_UNVERIFIED');
      externalStatus.textContent = `External research: ${n} validated research candles · account UNKNOWN · broker and closure unverified · confirmation BLOCKED. Storage: ${data.research.dataset_history_status || 'UNKNOWN'}.`;
    });
  });
  el('dataset-load').addEventListener('click', () => {
    const selected = account.value;
    if (!['DEMO','REAL','UNKNOWN'].includes(selected)) return;
    request('/api/dashboard/candle-datasets?account_context='+encodeURIComponent(selected),null,status, data => {
      if (typeof data.enabled !== 'boolean' || !Array.isArray(data.datasets) || data.datasets.length > 100) throw new Error('invalid list');
      resetOptions(primary,'Choose dataset'); resetOptions(secondary,'None'); list.replaceChildren();
      for (const row of data.datasets) {
        if (!row || row.account_context_claim !== selected || row.market_type !== 'NORMAL' || row.decision !== 'BLOCK' ||
            !/^[0-9a-f]{64}$/.test(row.id) || !['USER_CSV_UNVERIFIED','EXTERNAL_PROVIDER_UNVERIFIED'].includes(row.source_kind) ||
            (selected === 'UNKNOWN') !== (row.source_kind === 'EXTERNAL_PROVIDER_UNVERIFIED')) throw new Error('invalid scope');
        for (const select of [primary,secondary]) {
          const option = document.createElement('option'); option.value = row.id;
          option.textContent = `${row.asset} · ${row.period_seconds}s · ${row.source_kind} · ${row.candle_count} rows · ${row.id.slice(0,12)}`;
          select.append(option);
        }
      }
      status.textContent = data.enabled ? `${data.datasets.length} research datasets · select to replay or compare · live confirmation BLOCKED.` : 'Dataset storage disabled; restart with explicit opt-in · live confirmation BLOCKED.';
    });
  });
  el('dataset-replay').addEventListener('click', () => {
    const id = primary.value, context_id = secondary.value, selected = account.value;
    if (!/^[0-9a-f]{64}$/.test(id)) { status.textContent = 'Select a stored dataset.'; return; }
    const body = {id,account_context:selected}; if (context_id) body.context_id=context_id;
    request('/api/dashboard/candle-dataset-replay',body,status, data => {
      const source = selected === 'UNKNOWN' ? 'EXTERNAL_PROVIDER_UNVERIFIED' : 'UNVERIFIED_IMPORT';
      const count = renderReplay(data.research,selected,source);
      status.textContent = `Replayed ${count} unverified research candles · scope ${selected} · live confirmation BLOCKED.`;
    });
  });
  el('dataset-compare').addEventListener('click', () => {
    if (!/^[0-9a-f]{64}$/.test(primary.value) || !/^[0-9a-f]{64}$/.test(secondary.value)) { status.textContent = 'Select two same-scope datasets.'; return; }
    request('/api/dashboard/candle-dataset-compare',{left:primary.value,right:secondary.value,account_context:account.value},status,data => {
      const c=data.comparison;
      if (!c || c.classification !== 'UNVERIFIED_RESEARCH_COMPARISON' || c.decision !== 'BLOCK' || !Array.isArray(c.different_ohlc)) throw new Error('invalid comparison');
      list.replaceChildren(); status.textContent = `Research comparison: ${c.overlap} matching timestamps, ${c.different_ohlc.length} OHLC differences, ${c.left_only} left-only, ${c.right_only} right-only. Not source or broker verification; live confirmation BLOCKED.`;
      for (const t of c.different_ohlc) { const item=document.createElement('li'); item.textContent=`Different OHLC: ${t}`; list.append(item); }
    });
  });
})();
