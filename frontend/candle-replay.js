(() => {
  'use strict';
  const form = document.getElementById('replay-form');
  const status = document.getElementById('replay-status');
  const list = document.getElementById('replay-cycles');
  let requestVersion = 0;
  let controller = null;
  function clear(message) { list.replaceChildren(); status.textContent = message; }
  for (const id of ['replay-market', 'replay-account', 'replay-asset', 'replay-period', 'replay-horizon', 'replay-file', 'replay-context-file', 'replay-context-period']) document.getElementById(id).addEventListener('change', () => {
    requestVersion++;
    if (controller) controller.abort();
    clear('Account or market claim changed; prior import cleared.');
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      requestVersion++;
      if (controller) controller.abort();
      clear('Replay cleared while in background. Raw file is not stored; separately opted-in candle records may remain.');
    }
  });
  const previewButton = document.getElementById('replay-preview');
  if (previewButton) previewButton.addEventListener('click', async () => {
    if (controller) controller.abort();
    const version = ++requestVersion;
    const current = new AbortController(); controller = current;
    const timer = setTimeout(() => current.abort(), 10000);
    clear('Validating historical CSV locally…');
    try {
      const file = document.getElementById('replay-file').files[0];
      const asset = document.getElementById('replay-asset').value;
      const market = document.getElementById('replay-market').value;
      const account = document.getElementById('replay-account').value;
      const period = Number(document.getElementById('replay-period').value);
      if (!file || file.size > 100000 || market !== 'NORMAL' || !['DEMO','REAL'].includes(account)) throw new Error('invalid input');
      const bytes = new Uint8Array(await file.arrayBuffer());
      let binary = ''; for (const byte of bytes) binary += String.fromCharCode(byte);
      const response = await fetch('/api/dashboard/import-preview', {method:'POST', credentials:'same-origin', cache:'no-store', signal:current.signal,
        headers:{'Content-Type':'application/json'}, body:JSON.stringify({csv_base64:btoa(binary), asset, market_type:market, period_seconds:period, account_context:account})});
      if (!response.ok) throw new Error('preview unavailable');
      const p = (await response.json()).preview;
      if (document.hidden || version !== requestVersion) return;
      if (!p || p.provider_id !== 'local-csv-v1' || p.source_kind !== 'USER_CSV_UNVERIFIED' || p.eligibility !== 'BLOCKED' || p.decision !== 'BLOCK' ||
          !p.scope || p.scope.asset !== asset || p.scope.market_type !== market || p.scope.period_seconds !== period || p.scope.account_context_claim !== account ||
          !['VALIDATED','REJECTED'].includes(p.state) || !Array.isArray(p.issues) || typeof p.source_reference !== 'string') throw new Error('invalid preview');
      status.textContent = `CSV ${p.state} · ${p.candle_count} rows · ${p.source_reference} · ${p.first_start || 'no start'} to ${p.last_start || 'no end'}. Historical import only; account, closure, permission and broker identity unverified. Live signal BLOCKED. Preview does not store the file.`;
      for (const issue of p.issues) {
        const item = document.createElement('li');
        item.textContent = `Row ${Number.isInteger(issue.row) ? issue.row : 'file'}: ${issue.code}`;
        list.append(item);
      }
    } catch (_) {
      if (!document.hidden && version === requestVersion) clear('Preview failed. Check file, scope and connection; live signal remains WAIT.');
    } finally { clearTimeout(timer); if (controller === current) controller = null; }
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
      const horizon = Number(document.getElementById('replay-horizon').value);
      const market = document.getElementById('replay-market').value;
      const account = document.getElementById('replay-account').value;
      if (market !== 'NORMAL' || !['DEMO', 'REAL'].includes(account) || !file || file.size > 100000 ||
          !['EUR/USD','GBP/USD','USD/JPY','AUD/USD','USD/CAD','USD/CHF','NZD/USD','EUR/JPY'].includes(asset) ||
          ![60,180,300,900,1800,3600,14400].includes(period) || ![60,180,300,900,1800].includes(horizon)) throw new Error('invalid input');
      // Fatal UTF-8 decoding prevents replacement characters from changing source bytes.
      const csv = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(await file.arrayBuffer());
      const contextFile = document.getElementById('replay-context-file').files[0];
      const contextPeriod = Number(document.getElementById('replay-context-period').value);
      const request = {csv, asset, market_type:market, period_seconds:period, account_context:account, horizon_seconds:horizon};
      if (contextFile) {
        if (contextFile.size > 100000 || contextPeriod === period || ![60,180,300,900,1800,3600,14400].includes(contextPeriod)) throw new Error('invalid context');
        request.context_csv = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(await contextFile.arrayBuffer());
        request.context_period_seconds = contextPeriod;
      }
      if (document.hidden || version !== requestVersion) return;
      const response = await fetch('/api/dashboard/strict-market-research', {method: 'POST', credentials: 'same-origin', cache: 'no-store', signal: current.signal,
        headers: {'Content-Type': 'application/json'}, body: JSON.stringify(request)});
      if (response.status === 422) {
        const rejected = await response.json();
        if (document.hidden || version !== requestVersion) return;
        clear('Strict import rejected; no replay or live signal. See row issues below.');
        for (const [index, preview] of (Array.isArray(rejected.previews) ? rejected.previews : []).entries()) {
          for (const issue of (Array.isArray(preview.issues) ? preview.issues : [])) {
            const item = document.createElement('li');
            item.textContent = `File ${index + 1}, row ${Number.isInteger(issue.row) ? issue.row : 'file'}: ${issue.code}`;
            list.append(item);
          }
        }
        return;
      }
      if (!response.ok) throw new Error('replay unavailable');
      const data = (await response.json()).research;
      if (document.hidden || version !== requestVersion) return;
      if (!data || data.signal !== 'BLOCK' || data.source_status !== 'UNVERIFIED_IMPORT' || data.market_type_claim !== market ||
          data.account_context !== account || data.account_verification !== 'USER_CLAIM_UNVERIFIED' ||
          data.asset_claim !== asset || data.timeframe_seconds !== period ||
          data.engine_id !== 'REAL_RESEARCH' || !Array.isArray(data.cycles) || !data.counts) throw new Error('invalid response');
      list.replaceChildren();
      for (const cycle of data.cycles.slice(0, 2000)) {
        const line = document.createElement('li');
        const meta = cycle.microstructure;
        const names = Array.isArray(cycle.patterns) ? cycle.patterns.map(p => `${String(p.name).slice(0, 60)} (${String(p.rule).slice(0, 160)})`).join(', ') : '';
        const chartShapes = Array.isArray(cycle.chart_pattern_shapes) ? cycle.chart_pattern_shapes
          .filter(p => p && p.classification === 'UNVERIFIED_HISTORICAL_SHAPE' && p.confirmation === 'UNCONFIRMED' && p.directional_signal === false)
          .map(p => String(p.name).slice(0, 60)).join(', ') : '';
        const gates = Array.isArray(cycle.dual_critical_gates) ? cycle.dual_critical_gates.map(g => `${String(g.id).slice(0, 40)}: ${String(g.status).slice(0, 15)}`).join(', ') : '';
        const context = cycle.context;
        const causal = cycle.causal_context;
        const extra = cycle.context_hypotheses;
        const extraHints = extra && extra.classification === 'HISTORICAL_UNVERIFIED_RESEARCH' && extra.decision === 'BLOCK' &&
          extra.probability === null && Array.isArray(extra.hints) ? extra.hints.filter(h => h && h.confirmation === 'UNCONFIRMED' &&
            h.decision === 'BLOCK' && h.probability === null && h.classification === 'HISTORICAL_UNVERIFIED_HYPOTHESIS')
            .map(h => String(h.category).slice(0, 40)).join(', ') : '';
        const mtf = extra && extra.multi_timeframe;
        const mtfText = mtf && mtf.classification === 'HISTORICAL_UNVERIFIED_RESEARCH' && mtf.decision === 'BLOCK' &&
          mtf.confirmation === 'UNCONFIRMED' && mtf.probability === null && ['AGREE','DISAGREE','UNKNOWN'].includes(mtf.status) ? mtf.status : '';
        const technical = cycle.market_research && cycle.market_research.technical;
        const fmt = value => typeof value === 'number' && Number.isFinite(value) ? value.toPrecision(6) : 'INSUFFICIENT';
        const events = causal && Array.isArray(causal.events) ? causal.events.map(e => String(e.kind).slice(0, 40)).join(', ') : '';
        line.textContent = `${cycle.timestamp || 'Unknown time'} · ${cycle.cycle || 'INVALID'} · BLOCK · ${cycle.reason || ''}` +
          (meta ? ` · ${meta.direction} · body ${meta.body} · upper/lower wick ${meta.upper_wick}/${meta.lower_wick}` : '') +
          (context ? ` · structure ${context.structure} · regime ${context.regime}` : '') +
          (causal ? ` · prior-pivot context ${causal.status} · range ${causal.range_regime} · zones ${Array.isArray(causal.zones) ? causal.zones.length : 0}` : '') +
          (events ? ` · unconfirmed events: ${events}` : '') +
          (cycle.market_research ? ` · prior sample ${Number(cycle.market_research.prior_contiguous_candles) || 0} · NOT CALIBRATED` : '') +
          (technical && technical.status === 'HISTORICAL_UNVERIFIED' && technical.signal === 'BLOCK' ?
            ` · EMA 9/20/50/200 ${fmt(technical.ema_9)}/${fmt(technical.ema_20)}/${fmt(technical.ema_50)}/${fmt(technical.ema_200)} · RSI ${fmt(technical.rsi_14)} · ATR ${fmt(technical.atr_14_wilder)} · ADX ${fmt(technical.adx_14_wilder)}` : '') +
          (names ? ` · unconfirmed: ${names}` : '') + (chartShapes ? ` · unconfirmed chart shapes: ${chartShapes}` : '') +
          (extraHints ? ` · historical hypotheses: ${extraHints} (unconfirmed, no probability)` : '') +
          (mtfText ? ` · unconfirmed multi-timeframe candle-body context: ${mtfText} (timeframe claims unverified; not independent confirmation)` : '') +
          (gates ? ` · research gates: ${gates}` : '');
        list.append(line);
      }
      if (Array.isArray(data.zone_lifecycles)) {
        for (const item of data.zone_lifecycles.slice(0,100)) {
          if (!item || item.account_context_claim !== account || item.market_type_claim !== 'NORMAL' || item.asset_claim !== asset ||
              item.period_seconds !== period || item.classification !== 'HISTORICAL_UNVERIFIED_PIVOT_ZONE' ||
              item.confirmation !== 'UNCONFIRMED' || item.decision !== 'BLOCK' ||
              !['SUPPORT','RESISTANCE','SUPPLY_PROXY','DEMAND_PROXY'].includes(item.kind) ||
              !['UNRESOLVED','INVALIDATED','EXPIRED'].includes(item.status) || !Number.isInteger(item.strength) || item.strength < 1 || item.strength > 100) continue;
          const row = document.createElement('li');
          row.textContent = `OFFLINE PIVOT ZONE · ${item.kind} · ${item.status} · heuristic strength ${item.strength} · unconfirmed, not a signal`;
          list.append(row);
        }
      }
      if (Array.isArray(data.multi_timeframe_disagreements)) {
        for (const item of data.multi_timeframe_disagreements.slice(0,100)) {
          if (!item || item.account_context_claim !== account || item.market_type_claim !== 'NORMAL' || item.asset_claim !== asset ||
              item.period_seconds !== period || item.classification !== 'HISTORICAL_UNVERIFIED_MTF_DISAGREEMENT' ||
              item.confirmation !== 'UNCONFIRMED' || item.decision !== 'BLOCK' ||
              !['UNRESOLVED','INVALIDATED','EXPIRED'].includes(item.status)) continue;
          const row = document.createElement('li');
          row.textContent = `OFFLINE DISAGREEMENT · ${item.status} · unconfirmed candle-body context, not a signal`;
          list.append(row);
        }
      }
      if (Array.isArray(data.directional_pattern_hypotheses)) {
        const eventStates = new Set(['CREATED','FOLLOW_THROUGH_HYPOTHESIS','RETEST_HYPOTHESIS','INVALIDATED','EXPIRED']);
        for (const item of data.directional_pattern_hypotheses.slice(0,100)) {
          if (!item || item.account_context_claim !== account || item.market_type_claim !== 'NORMAL' || item.asset_claim !== asset ||
              item.period_seconds_claim !== period || item.classification !== 'HISTORICAL_UNVERIFIED_DIRECTIONAL_HYPOTHESIS' ||
              item.confirmation !== 'UNCONFIRMED' || item.probability !== null || item.decision !== 'BLOCK' ||
              !['UNRESOLVED','INVALIDATED','EXPIRED'].includes(item.status) || typeof item.name !== 'string' ||
              !['UP','DOWN'].includes(item.side) || !Array.isArray(item.events) || item.events.length < 1 || item.events.length > 6 ||
              item.events.some(e => !e || !eventStates.has(e.state))) continue;
          const row = document.createElement('li');
          row.textContent = `OFFLINE DIRECTIONAL HYPOTHESIS · ${item.name.slice(0,100)} · ${item.events.map(e => e.state).join(' → ')} · ${item.status} · unconfirmed; not a signal`;
          list.append(row);
        }
      }
      if (Array.isArray(data.pattern_lifecycles)) {
        for (const item of data.pattern_lifecycles.slice(0,100)) {
          if (!item || item.account_context_claim !== account || item.market_type_claim !== 'NORMAL' || item.asset_claim !== asset ||
              item.period_seconds !== period || item.classification !== 'HISTORICAL_UNVERIFIED_SHAPE_LIFECYCLE' ||
              item.confirmation !== 'UNCONFIRMED' || item.decision !== 'BLOCK' ||
              !['UNRESOLVED','INVALIDATED','EXPIRED'].includes(item.status) || typeof item.name !== 'string') continue;
          const row = document.createElement('li');
          row.textContent = `OFFLINE SHAPE · ${item.name.slice(0,100)} · ${item.status} · generic range heuristic, unconfirmed, not a signal`;
          list.append(row);
        }
      }
      const early = data.early_research;
      if (early && early.status === 'EXPERIMENTAL_UNVERIFIED' && early.probability === null && Array.isArray(early.records)) {
        for (const item of early.records.slice(0, 100)) {
          if (!item || item.decision !== 'BLOCK' || item.account_context_claim !== account || item.market_type_claim !== 'NORMAL' ||
              item.asset_claim !== asset || item.period_seconds !== period || item.horizon_seconds !== horizon ||
              typeof item.prediction_at !== 'string' || item.prediction_at.length > 40 || item.probability !== null ||
              item.classification !== 'HYPOTHETICAL_UNVERIFIED_IMPORT' || item.calibration_status !== 'INSUFFICIENT_VALIDATION' ||
              !['Early Bullish','Early Bearish'].includes(item.category) || !item.outcome ||
              item.outcome.classification !== 'HYPOTHETICAL_ONLY' || !['CORRECT','INCORRECT','DRAW','UNKNOWN'].includes(item.outcome.result)) continue;
          const row = document.createElement('li');
          row.textContent = `OFFLINE HYPOTHETICAL · ${item.category} · ${String(item.prediction_at).slice(0,40)} · ${item.horizon_seconds}s · ${item.outcome.result} · NOT a live warning, broker outcome or probability`;
          list.append(row);
        }
      }
      if (early && early.status === 'DISABLED_TIMEFRAME_MAPPING') {
        const row = document.createElement('li');
        row.textContent = 'Hypothetical horizon disabled: it must be a whole number of input candles.';
        list.append(row);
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
      const earlyMessages = {DISABLED:'Offline hypothesis recording is off.', RECORDED_HYPOTHESES:'Offline hypotheses saved.',
        ALREADY_RECORDED:'Offline hypotheses already recorded.', NO_HYPOTHESES:'No offline hypotheses to save.', ERROR:'Offline hypotheses could not be saved.'};
      const earlyMessage = earlyMessages[data.early_history_status] || 'Offline hypothesis history status unavailable.';
      const mtfMessages = {DISABLED:'Multi-timeframe recording is off.', RECORDED:'Multi-timeframe snapshots saved.',
        ALREADY_RECORDED:'Multi-timeframe snapshots already recorded.', NO_SNAPSHOTS:'No multi-timeframe snapshots to save.', ERROR:'Multi-timeframe snapshots could not be saved.'};
      const mtfMessage = mtfMessages[data.mtf_history_status] || 'Multi-timeframe history status unavailable.';
      const patternMessages = {DISABLED:'Pattern recording is off.', RECORDED:'Pattern history saved.',
        ALREADY_RECORDED:'Pattern history already recorded.', NO_PATTERNS:'No shapes to record.', ERROR:'Pattern history could not be saved.'};
      const patternMessage = patternMessages[data.pattern_history_status] || 'Pattern history status unavailable.';
      const zoneMessages = {DISABLED:'Zone recording is off.', RECORDED:'Zone history saved.',
        ALREADY_RECORDED:'Zone history already recorded.', NO_ZONES:'No zones to record.', ERROR:'Zone history could not be saved.'};
      const zoneMessage = zoneMessages[data.zone_history_status] || 'Zone history status unavailable.';
      const datasetMessage = data.dataset_history_status === 'RECORDED_OR_EXISTING' ? 'Opt-in unverified candle dataset saved locally.' : data.dataset_history_status === 'ERROR' ? 'Candle dataset storage failed; replay is response-only.' : 'Candle dataset storage disabled or unavailable.';
      status.textContent = `UNVERIFIED HISTORICAL IMPORT · BLOCK · ${account} (user claim) · ${market} · ${data.engine_id} · NOT CALIBRATED · analyzed ${data.counts.ANALYZED}, missed ${data.counts.MISSED}, incomplete ${data.counts.INCOMPLETE}, invalid ${data.counts.INVALID}. Research partitions ${foldCount}; experimental candle-only walk-forward folds ${experimentFolds}. Hypothetical outcomes on unverified data, idealized next-open fill, no broker or profitability evidence. ${historyMessage} ${earlyMessage} ${mtfMessage} ${patternMessage} ${zoneMessage} ${datasetMessage} Not live, not trading advice.`;
    } catch (_) {
      if (!document.hidden && version === requestVersion) clear('Import failed or unavailable. Verify CSV, market claim, size, pair and timeframe.');
    } finally {
      clearTimeout(timer);
      if (version === requestVersion) controller = null;
    }
  });
})();
