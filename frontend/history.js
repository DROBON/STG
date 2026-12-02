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
  const screenStatus = document.getElementById('screen-history-status');
  const screenList = document.getElementById('screen-history-list');
  if (screenStatus && screenList) {
    let screenEpoch = 0, screenInflight = false;
    const screenReasons = {
      UNANCHORED:['FIRST_DELIVERED_FRAME','CONSECUTIVE_CLIENT_CLAIMS','DELIVERY_GAP','SEGMENT_OR_CONTEXT_CHANGED'],
      UNKNOWN:['NO_ASSOCIATION_CLAIM','INVALID_GEOMETRY'],
      UNAVAILABLE:['NO_OBSERVATION','AWAITING_FRAME','MARKET_REVISION_CHANGED','INVALID_CLAIM','STALE_OR_REPLAYED_FRAME',
        'CHART_CONTEXT_CHANGED','INVALID_ASSOCIATION','INVALID_ESTIMATE','STOPPED_OR_RETIRED','LEASE_STALE_OR_REVOKED','FRAME_STALE']
    };
    const clearScreen = message => { screenList.replaceChildren(); screenStatus.textContent = message; };
    async function refreshScreen() {
      if (screenInflight || document.hidden) return;
      screenInflight = true; const captured = screenEpoch;
      const controller = new AbortController(); const timer = setTimeout(() => controller.abort(), 4000);
      try {
        const response = await fetch('/api/dashboard/screen-history', {cache:'no-store', credentials:'same-origin', signal:controller.signal});
        if (!response.ok) throw new Error('unavailable');
        const data = await response.json();
        if (document.hidden || captured !== screenEpoch) return;
        if (data.account_context !== 'UNKNOWN' || typeof data.enabled !== 'boolean' || !Array.isArray(data.events) ||
            !['DISABLED','ENABLED','ERROR'].includes(data.recording_status) ||
            (data.enabled === (data.recording_status === 'DISABLED'))) throw new Error('invalid');
        if (!data.enabled) { clearScreen('Screen diagnostic recording is off.'); return; }
        screenList.replaceChildren();
        for (const item of data.events.slice(0, 30)) {
          if (!item || item.account_context !== 'UNKNOWN' || item.classification !== 'UNVERIFIED_DIAGNOSTIC' || item.decision !== 'BLOCK' ||
              item.market_type_claim !== 'NORMAL' || typeof item.asset_claim !== 'string' || !/^[A-Z]{3}\/[A-Z]{3,4}$/.test(item.asset_claim) ||
              !Number.isFinite(item.at) || !Object.prototype.hasOwnProperty.call(screenReasons, item.state) ||
              !screenReasons[item.state].includes(item.reason)) continue;
          const row = document.createElement('li');
          row.textContent = `${new Date(item.at * 1000).toLocaleString()} · ${item.asset_claim} claim · ${item.state}: ${item.reason} · UNKNOWN account · BLOCK`;
          screenList.append(row);
        }
        screenStatus.textContent = data.recording_status === 'ERROR' ? 'Screen diagnostic recording error; history may be incomplete.' :
          (screenList.children.length ? 'Unverified diagnostic transitions only; not candle history.' : 'No screen diagnostic transitions.');
      } catch (_) { if (!document.hidden && captured === screenEpoch) clearScreen('Screen diagnostic history unavailable.'); }
      finally { clearTimeout(timer); screenInflight = false; if (!document.hidden && captured !== screenEpoch) refreshScreen(); }
    }
    document.addEventListener('visibilitychange', () => {
      screenEpoch++;
      if (document.hidden) clearScreen('Screen diagnostic history hidden in background.'); else refreshScreen();
    });
    refreshScreen(); setInterval(refreshScreen, 15000);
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
  const zoneStatus = document.getElementById('zone-status');
  const zoneList = document.getElementById('zone-list');
  const zoneAccount = document.getElementById('zone-account');
  if (zoneStatus && zoneList && zoneAccount) {
    let version = 0, controller = null;
    const clearZones = msg => { zoneList.replaceChildren(); zoneStatus.textContent = msg; };
    async function refreshZones() {
      const account = zoneAccount.value, captured = ++version;
      if (controller) controller.abort();
      if (document.hidden || !['DEMO','REAL'].includes(account)) { clearZones('Zone history hidden.'); return; }
      const request = new AbortController(); controller = request;
      const timer = setTimeout(() => request.abort(), 4000);
      try {
        const response = await fetch('/api/dashboard/zone-history?account_context=' + account,
          {cache:'no-store', credentials:'same-origin', signal:request.signal});
        if (!response.ok) throw new Error('unavailable');
        const data = await response.json();
        if (document.hidden || captured !== version) return;
        if (!data.enabled) { clearZones('Zone recording is off.'); return; }
        if (!Array.isArray(data.zones)) throw new Error('invalid');
        zoneList.replaceChildren();
        for (const item of data.zones.slice(0,30)) {
          if (!item || item.account_context_claim !== account || item.market_type_claim !== 'NORMAL' ||
              !/^[A-Z]{3}\/[A-Z]{3}$/.test(item.asset_claim) || !['SUPPORT','RESISTANCE','SUPPLY_PROXY','DEMAND_PROXY'].includes(item.kind) ||
              item.classification !== 'HISTORICAL_UNVERIFIED_PIVOT_ZONE' || item.confirmation !== 'UNCONFIRMED' ||
              item.decision !== 'BLOCK' || !['UNRESOLVED','INVALIDATED','EXPIRED'].includes(item.status) ||
              !Number.isInteger(item.strength) || item.strength < 1 || item.strength > 100) continue;
          const row = document.createElement('li');
          row.textContent = `OFFLINE PIVOT ZONE · ${account} claim · ${item.asset_claim} · ${item.kind} · ${item.status} · heuristic strength ${item.strength} · unconfirmed · BLOCK`;
          zoneList.append(row);
        }
        zoneStatus.textContent = zoneList.children.length ? 'Historical pivot zones/proxies only; not signals.' : 'No zones for this account.';
      } catch (_) {
        if (!document.hidden && captured === version) clearZones('Zone history unavailable.');
      } finally { clearTimeout(timer); if (captured === version) controller = null; }
    }
    zoneAccount.addEventListener('change', refreshZones);
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) { version++; if (controller) controller.abort(); clearZones('Zone history hidden in background.'); }
      else refreshZones();
    });
    refreshZones(); setInterval(refreshZones, 15000);
  }
  const patternStatus = document.getElementById('pattern-status');
  const patternList = document.getElementById('pattern-list');
  const patternAccount = document.getElementById('pattern-account');
  if (patternStatus && patternList && patternAccount) {
    let version = 0, controller = null;
    const clearPatterns = msg => { patternList.replaceChildren(); patternStatus.textContent = msg; };
    async function refreshPatterns() {
      const account = patternAccount.value, captured = ++version;
      if (controller) controller.abort();
      if (document.hidden || !['DEMO','REAL'].includes(account)) { clearPatterns('Pattern history hidden.'); return; }
      const request = new AbortController(); controller = request;
      const timer = setTimeout(() => request.abort(), 4000);
      try {
        const response = await fetch('/api/dashboard/pattern-history?account_context=' + account,
          {cache:'no-store', credentials:'same-origin', signal:request.signal});
        if (!response.ok) throw new Error('unavailable');
        const data = await response.json();
        if (document.hidden || captured !== version) return;
        if (!data.enabled) { clearPatterns('Pattern recording is off.'); return; }
        if (!Array.isArray(data.patterns)) throw new Error('invalid');
        patternList.replaceChildren();
        for (const item of data.patterns.slice(0,30)) {
          if (!item || item.account_context_claim !== account || item.market_type_claim !== 'NORMAL' ||
              !/^[A-Z]{3}\/[A-Z]{3}$/.test(item.asset_claim) || typeof item.name !== 'string' || item.name.length > 100 ||
              item.classification !== 'HISTORICAL_UNVERIFIED_SHAPE_LIFECYCLE' || item.confirmation !== 'UNCONFIRMED' ||
              item.decision !== 'BLOCK' || !['UNRESOLVED','INVALIDATED','EXPIRED'].includes(item.status)) continue;
          const row = document.createElement('li');
          row.textContent = `OFFLINE SHAPE · ${account} claim · ${item.asset_claim} · ${item.name} · ${item.status} · unconfirmed generic range heuristic · BLOCK`;
          patternList.append(row);
        }
        patternStatus.textContent = patternList.children.length ? 'Historical shapes only; not signals.' : 'No shapes for this account.';
      } catch (_) {
        if (!document.hidden && captured === version) clearPatterns('Pattern history unavailable.');
      } finally { clearTimeout(timer); if (captured === version) controller = null; }
    }
    patternAccount.addEventListener('change', refreshPatterns);
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) { version++; if (controller) controller.abort(); clearPatterns('Pattern history hidden in background.'); }
      else refreshPatterns();
    });
    refreshPatterns(); setInterval(refreshPatterns, 15000);
  }
  const mtfStatus = document.getElementById('mtf-status');
  const mtfList = document.getElementById('mtf-list');
  const mtfAccount = document.getElementById('mtf-account');
  if (mtfStatus && mtfList && mtfAccount) {
    let version = 0, controller = null;
    const clearMtf = msg => { mtfList.replaceChildren(); mtfStatus.textContent = msg; };
    async function refreshMtf() {
      const account = mtfAccount.value, captured = ++version;
      if (controller) controller.abort();
      if (document.hidden || !['DEMO','REAL'].includes(account)) { clearMtf('Multi-timeframe history hidden.'); return; }
      const request = new AbortController(); controller = request;
      const timer = setTimeout(() => request.abort(), 4000);
      try {
        const response = await fetch('/api/dashboard/mtf-history?account_context=' + account,
          {cache:'no-store', credentials:'same-origin', signal:request.signal});
        if (!response.ok) throw new Error('unavailable');
        const data = await response.json();
        if (document.hidden || captured !== version) return;
        if (!data.enabled) { clearMtf('Multi-timeframe recording is off.'); return; }
        if (!Array.isArray(data.snapshots)) throw new Error('invalid');
        mtfList.replaceChildren();
        for (const item of data.snapshots.slice(0,30)) {
          const ev = item && item.evidence;
          if (!ev || ev.account_context_claim !== account || ev.market_type_claim !== 'NORMAL' ||
              !/^[A-Z]{3}\/[A-Z]{3}$/.test(ev.asset_claim) || typeof ev.as_of !== 'string' || ev.as_of.length > 40 ||
              item.classification !== 'HISTORICAL_UNVERIFIED_RESEARCH' || item.confirmation !== 'UNCONFIRMED' ||
              item.decision !== 'BLOCK' || item.probability !== null || !['AGREE','DISAGREE','UNKNOWN'].includes(item.status)) continue;
          const row = document.createElement('li');
          row.textContent = `OFFLINE UNCONFIRMED · ${account} claim · ${ev.asset_claim} · ${ev.as_of} · unverified timeframe claims, candle bodies ${item.status} · BLOCK`;
          mtfList.append(row);
        }
        if (Array.isArray(data.disagreements)) {
          for (const item of data.disagreements.slice(0,30)) {
            if (!item || item.account_context_claim !== account || item.market_type_claim !== 'NORMAL' ||
                !/^[A-Z]{3}\/[A-Z]{3}$/.test(item.asset_claim) || item.classification !== 'HISTORICAL_UNVERIFIED_MTF_DISAGREEMENT' ||
                item.confirmation !== 'UNCONFIRMED' || item.decision !== 'BLOCK' ||
                !['UNRESOLVED','INVALIDATED','EXPIRED'].includes(item.status)) continue;
            const row = document.createElement('li');
            row.textContent = `OFFLINE DISAGREEMENT · ${account} claim · ${item.asset_claim} · ${item.status} · unconfirmed · BLOCK`;
            mtfList.append(row);
          }
        }
        mtfStatus.textContent = mtfList.children.length ? 'Historical snapshots and disagreement episodes only; not a signal.' : 'No snapshots for this account.';
      } catch (_) {
        if (!document.hidden && captured === version) clearMtf('Multi-timeframe history unavailable.');
      } finally { clearTimeout(timer); if (captured === version) controller = null; }
    }
    mtfAccount.addEventListener('change', refreshMtf);
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) { version++; if (controller) controller.abort(); clearMtf('Multi-timeframe history hidden in background.'); }
      else refreshMtf();
    });
    refreshMtf(); setInterval(refreshMtf, 15000);
  }
  refresh();
  setInterval(refresh, 15000);
})();
