(() => {
  'use strict';
  const form = document.getElementById('replay-form');
  const status = document.getElementById('replay-status');
  const list = document.getElementById('replay-cycles');
  let requestVersion = 0;
  let controller = null;
  function clear(message) { list.replaceChildren(); status.textContent = message; }
  document.getElementById('replay-market').addEventListener('change', () => {
    requestVersion++;
    if (controller) controller.abort();
    clear('Market claim changed; prior import cleared.');
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      requestVersion++;
      if (controller) controller.abort();
      clear('Replay cleared while in background. Imported file is not stored.');
    }
  });
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (controller) controller.abort();
    const version = ++requestVersion;
    const current = new AbortController();
    controller = current;
    const timer = setTimeout(() => current.abort(), 10000);
    clear('Analyzing historical import locally…');
    try {
      const file = document.getElementById('replay-file').files[0];
      const asset = document.getElementById('replay-asset').value.trim();
      const period = Number(document.getElementById('replay-period').value);
      const market = document.getElementById('replay-market').value;
      if (!['NORMAL', 'OTC'].includes(market) || !file || file.size > 100000 || !/^[A-Z]{3}\/[A-Z]{3,4}$/.test(asset) || !Number.isInteger(period) || period < 1 || period > 86400) throw new Error('invalid input');
      const csv = await file.text();
      if (document.hidden || version !== requestVersion) return;
      const response = await fetch('/api/dashboard/market-research', {method: 'POST', credentials: 'same-origin', cache: 'no-store', signal: current.signal,
        headers: {'Content-Type': 'application/json'}, body: JSON.stringify({csv, asset, market_type: market, period_seconds: period})});
      if (!response.ok) throw new Error('replay unavailable');
      const data = (await response.json()).research;
      if (document.hidden || version !== requestVersion) return;
      if (!data || data.signal !== 'BLOCK' || data.source_status !== 'UNVERIFIED_IMPORT' || data.market_type_claim !== market ||
          data.engine_id !== (market === 'OTC' ? 'OTC_RESEARCH' : 'REAL_RESEARCH') || !Array.isArray(data.cycles) || !data.counts) throw new Error('invalid response');
      list.replaceChildren();
      for (const cycle of data.cycles.slice(0, 2000)) {
        const line = document.createElement('li');
        const meta = cycle.microstructure;
        const names = Array.isArray(cycle.patterns) ? cycle.patterns.map(p => `${String(p.name).slice(0, 60)} (${String(p.rule).slice(0, 160)})`).join(', ') : '';
        const gates = Array.isArray(cycle.dual_critical_gates) ? cycle.dual_critical_gates.map(g => `${String(g.id).slice(0, 40)}: ${String(g.status).slice(0, 15)}`).join(', ') : '';
        const context = cycle.context;
        const causal = cycle.causal_context;
        const events = causal && Array.isArray(causal.events) ? causal.events.map(e => String(e.kind).slice(0, 40)).join(', ') : '';
        line.textContent = `${cycle.timestamp || 'Unknown time'} · ${cycle.cycle || 'INVALID'} · BLOCK · ${cycle.reason || ''}` +
          (meta ? ` · ${meta.direction} · body ${meta.body} · upper/lower wick ${meta.upper_wick}/${meta.lower_wick}` : '') +
          (context ? ` · structure ${context.structure} · regime ${context.regime}` : '') +
          (causal ? ` · prior-pivot context ${causal.status} · range ${causal.range_regime} · zones ${Array.isArray(causal.zones) ? causal.zones.length : 0}` : '') +
          (events ? ` · unconfirmed events: ${events}` : '') +
          (cycle.market_research ? ` · prior sample ${Number(cycle.market_research.prior_contiguous_candles) || 0} · NOT CALIBRATED` : '') +
          (names ? ` · unconfirmed: ${names}` : '') + (gates ? ` · research gates: ${gates}` : '');
        list.append(line);
      }
      const wf = data.walk_forward_research;
      const foldCount = wf && wf.status === 'PARTITION_ONLY' && Array.isArray(wf.folds) ? Math.min(wf.folds.length, 200) : 0;
      const experiment = data.candle_walk_forward;
      const experimentFolds = experiment && experiment.status === 'EXPERIMENTAL_UNVERIFIED' && Array.isArray(experiment.folds) ? Math.min(experiment.folds.length, 200) : 0;
      const historyMessages = {
        DISABLED: 'Research outcome history is off.',
        RECORDED_HYPOTHETICAL_ONLY: 'Hypothetical research summary saved locally.',
        ALREADY_RECORDED_HYPOTHETICAL_ONLY: 'Identical hypothetical research summary already recorded.',
        NO_HYPOTHETICAL_FOLDS: 'No hypothetical folds available to record.',
        ERROR: 'Research outcome history could not be saved.'
      };
      const historyMessage = historyMessages[data.outcome_history_status] || 'Research outcome history status unavailable.';
      status.textContent = `UNVERIFIED HISTORICAL IMPORT · BLOCK · ${market} · ${data.engine_id} · NOT CALIBRATED · analyzed ${data.counts.ANALYZED}, missed ${data.counts.MISSED}, incomplete ${data.counts.INCOMPLETE}, invalid ${data.counts.INVALID}. Research partitions ${foldCount}; experimental candle-only walk-forward folds ${experimentFolds}. Hypothetical outcomes on unverified data, idealized next-open fill, no broker or profitability evidence. ${historyMessage} Not live, not trading advice.`;
    } catch (_) {
      if (!document.hidden && version === requestVersion) clear('Import failed or unavailable. Verify CSV, market claim, size, pair and timeframe.');
    } finally {
      clearTimeout(timer);
      if (version === requestVersion) controller = null;
    }
  });
})();
