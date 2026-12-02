(() => {
  'use strict';
  const status = document.getElementById('history-status');
  const list = document.getElementById('history-list');
  let inflight = false;
  let epoch = 0;
  function clear(message) {
    list.replaceChildren();
    status.textContent = message;
  }
  async function refresh() {
    if (inflight || document.hidden) return;
    inflight = true;
    const captured = epoch;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 4000);
    try {
      const response = await fetch('/api/dashboard/history', {cache: 'no-store', credentials: 'same-origin', signal: controller.signal});
      if (!response.ok) throw new Error('unavailable');
      const data = await response.json();
      if (document.hidden || captured !== epoch) return;
      if (!data.enabled) { clear('History recording is off. It can be enabled locally in Termux.'); return; }
      if (!Array.isArray(data.observations)) throw new Error('invalid');
      list.replaceChildren();
      for (const item of data.observations.slice(0, 30)) {
        if (!Number.isFinite(item.observed_at) || typeof item.asset !== 'string' ||
            item.asset.length > 16 || !['NORMAL', 'OTC', 'UNKNOWN'].includes(item.market_type)) continue;
        const date = new Date(item.observed_at * 1000);
        if (!Number.isFinite(date.getTime())) continue;
        const row = document.createElement('li');
        row.textContent = `${date.toISOString()} · ${item.asset || 'Market unknown'} · ${item.market_type} · UNVERIFIED`;
        list.append(row);
      }
      status.textContent = list.children.length ? 'Recent observations · up to 30 shown' : 'No stored observations.';
    } catch (_) {
      if (!document.hidden && captured === epoch) clear('History unavailable.');
    } finally {
      clearTimeout(timer);
      inflight = false;
      if (!document.hidden && captured !== epoch) refresh();
    }
  }
  document.addEventListener('visibilitychange', () => {
    epoch += 1;
    if (document.hidden) clear('History hidden while dashboard is in background.');
    else refresh();
  });
  // Separate research-only history; this cannot display an observation as a verified outcome.
  const outcomeStatus = document.getElementById('outcome-status');
  const outcomeList = document.getElementById('outcome-list');
  const outcomeFilter = document.getElementById('outcome-filter');
  const outcomeAccount = document.getElementById('outcome-account');
  if (outcomeStatus && outcomeList && outcomeFilter && outcomeAccount) {
    const categories = ['HYPOTHETICAL_BACKTEST', 'VERIFIED_BROKER_OUTCOME', 'UNVERIFIED_OBSERVATION', 'UNKNOWN_OUTCOME'];
    let version = 0;
    let controller = null;
    function clearOutcomes(message) { outcomeList.replaceChildren(); outcomeStatus.textContent = message; }
    async function refreshOutcomes() {
      const category = outcomeFilter.value;
      const account = outcomeAccount.value;
      const captured = ++version;
      if (controller) controller.abort();
      if (document.hidden || !categories.includes(category) || !['UNKNOWN','DEMO','REAL'].includes(account)) { clearOutcomes('Outcome history hidden or unavailable.'); return; }
      const request = new AbortController(); controller = request;
      const timer = setTimeout(() => request.abort(), 4000);
      try {
        const response = await fetch('/api/dashboard/outcomes?category=' + category + '&account_context=' + account,
          {cache: 'no-store', credentials: 'same-origin', signal: request.signal});
        if (!response.ok) throw new Error('unavailable');
        const data = await response.json();
        if (document.hidden || version !== captured) return;
        if (!data.enabled) { clearOutcomes('Research outcome history is off; opt in locally.'); return; }
        if (!Array.isArray(data.outcomes)) throw new Error('invalid');
        outcomeList.replaceChildren();
        for (const item of data.outcomes.slice(0, 30)) {
          if (category !== 'HYPOTHETICAL_BACKTEST' || item.account_context !== account || item.classification !== category || item.broker_outcome !== false ||
              item.source_identity !== 'USER_CSV_UNVERIFIED' || item.verification !== 'NOT_AUTHENTICATED' ||
              !Number.isFinite(item.recorded_at) || !/^[A-Z]{3}\/[A-Z]{3,4}$/.test(item.asset_claim) ||
              !(account === 'UNKNOWN' ? ['NORMAL', 'OTC'].includes(item.market_type_claim) : item.market_type_claim === 'NORMAL') ||
              !['correct','incorrect','draw','period_seconds','fold_index'].every(k => Number.isInteger(item[k]) && item[k] >= 0)) continue;
          const date = new Date(item.recorded_at * 1000);
          if (!Number.isFinite(date.getTime())) continue;
          const row = document.createElement('li');
          row.textContent = `${date.toISOString()} · ${account} (unverified) · ${item.asset_claim} · ${item.market_type_claim} · ${item.period_seconds}s · fold ${item.fold_index} · HYPOTHETICAL only · correct ${item.correct}, incorrect ${item.incorrect}, draw ${item.draw} · not broker outcomes`;
          outcomeList.append(row);
        }
        outcomeStatus.textContent = outcomeList.children.length ? 'Hypothetical unverified research only; no real outcomes.' : 'No records in this classification.';
      } catch (_) {
        if (!document.hidden && captured === version) clearOutcomes('Outcome history unavailable.');
      } finally {
        clearTimeout(timer);
        if (version === captured) controller = null;
      }
    }
    outcomeFilter.addEventListener('change', refreshOutcomes);
    outcomeAccount.addEventListener('change', refreshOutcomes);
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) { version++; if (controller) controller.abort(); clearOutcomes('Outcome history hidden in background.'); }
      else refreshOutcomes();
    });
    refreshOutcomes();
    setInterval(refreshOutcomes, 15000);
  }
  const earlyStatus = document.getElementById('early-status');
  const earlyList = document.getElementById('early-list');
  const earlyAccount = document.getElementById('early-account');
  if (earlyStatus && earlyList && earlyAccount) {
    let version = 0, controller = null;
    const clearEarly = msg => { earlyList.replaceChildren(); earlyStatus.textContent = msg; };
    async function refreshEarly() {
      const account = earlyAccount.value, captured = ++version;
      if (controller) controller.abort();
      if (document.hidden || !['DEMO','REAL'].includes(account)) { clearEarly('Offline hypotheses hidden.'); return; }
      const request = new AbortController(); controller = request;
      const timer = setTimeout(() => request.abort(), 4000);
      try {
        const response = await fetch('/api/dashboard/early-history?account_context=' + account,
          {cache:'no-store', credentials:'same-origin', signal:request.signal});
        if (!response.ok) throw new Error('unavailable');
        const data = await response.json();
        if (document.hidden || captured !== version) return;
        if (!data.enabled) { clearEarly('Offline hypothesis recording is off.'); return; }
        if (!Array.isArray(data.hypotheses)) throw new Error('invalid');
        earlyList.replaceChildren();
        for (const item of data.hypotheses.slice(0,30)) {
          if (!item || item.account_context_claim !== account || item.market_type_claim !== 'NORMAL' ||
              item.classification !== 'HYPOTHETICAL_UNVERIFIED_IMPORT' || item.state !== 'EXPERIMENTAL_RESEARCH_ONLY' ||
              item.decision !== 'BLOCK' || item.probability !== null || !['Early Bullish','Early Bearish'].includes(item.category) ||
              typeof item.prediction_at !== 'string' || item.prediction_at.length > 40 ||
              !/^[A-Z]{3}\/[A-Z]{3}$/.test(item.asset_claim) || !Number.isInteger(item.period_seconds) ||
              !Number.isInteger(item.horizon_seconds)) continue;
          const life = item.lifecycle;
          const historicalState = life && life.classification === 'HISTORICAL_UNVERIFIED_REPLAY' &&
            ['UNRESOLVED','INVALIDATED','EXPIRED'].includes(life.status) ? life.status : 'UNKNOWN';
          const row = document.createElement('li');
          row.textContent = `OFFLINE HYPOTHETICAL · ${account} (unverified) · ${item.asset_claim} · ${item.category} · ${item.prediction_at} · ${item.horizon_seconds}s · historical lifecycle ${historicalState} · NOT a live signal or outcome`;
          earlyList.append(row);
        }
        earlyStatus.textContent = earlyList.children.length ? 'Historical research only; not a live warning.' : 'No offline hypotheses for this account.';
      } catch (_) {
        if (!document.hidden && captured === version) clearEarly('Offline hypothesis history unavailable.');
      } finally { clearTimeout(timer); if (captured === version) controller = null; }
    }
    earlyAccount.addEventListener('change', refreshEarly);
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) { version++; if (controller) controller.abort(); clearEarly('Offline hypotheses hidden in background.'); }
      else refreshEarly();
    });
    refreshEarly(); setInterval(refreshEarly, 15000);
  }
  refresh();
  setInterval(refresh, 15000);
})();
