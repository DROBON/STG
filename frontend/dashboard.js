(() => {
  'use strict';
  const el = (id) => document.getElementById(id);
  let inflight = false;
  let visibilityGeneration = 0;
  function clearStatus(message) {
    el('connection').classList.remove('online');
    el('connection').innerHTML = '<span class="dot"></span> OFFLINE';
    el('bridge').textContent = 'OFFLINE';
    el('scanner').textContent = 'UNAVAILABLE';
    el('pair').textContent = 'Market unknown';
    el('market-type').textContent = 'UNKNOWN';
    el('detection').textContent = 'UNKNOWN';
    el('observed').textContent = '—';
    el('market-note').textContent = 'No current observation';
    el('feed').textContent = 'UNAVAILABLE';
    el('price').textContent = 'UNAVAILABLE';
    el('signal').textContent = 'WAIT';
    el('reason').textContent = message;
  }
  async function refresh() {
    if (inflight) return;
    inflight = true;
    const generation = visibilityGeneration;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 4000);
    try {
      const response = await fetch('/api/dashboard/status', {cache: 'no-store', credentials: 'same-origin', signal: controller.signal});
      if (document.hidden || generation !== visibilityGeneration) return;
      if (response.status === 401) { clearStatus('Session expired. Sign in again.'); return; }
      if (!response.ok) throw new Error('status unavailable');
      const payload = await response.json();
      if (document.hidden || generation !== visibilityGeneration) return;
      const status = payload.status;
      if (!status || !status.detection) throw new Error('invalid response');
      const detection = status.detection;
      const recognized = detection.status === 'UNVERIFIED' && typeof detection.asset === 'string' && detection.asset.length <= 16 && ['NORMAL','OTC'].includes(detection.market_type);
      el('connection').classList.add('online');
      el('connection').innerHTML = '<span class="dot"></span> CONNECTED';
      el('bridge').textContent = 'CONNECTED';
      const scan = status.scanner && typeof status.scanner.status === 'string' ? status.scanner.status : 'UNAVAILABLE';
      const knownScanStates = ['UNREPORTED', 'SCAN_STOPPED', 'SCAN_INTERRUPTED', 'SCREEN_LOCKED', 'SCREEN_UNAVAILABLE',
        'TARGET_NOT_FOREGROUND', 'SETTINGS_REQUIRED', 'RESYNC_REQUIRED', 'HEADER_UNAVAILABLE', 'MARKET_NOT_DETECTED',
        'HEADER_OBSERVED_UNVERIFIED', 'STALE', 'UNAVAILABLE'];
      el('scanner').textContent = knownScanStates.includes(scan) ? scan.replace(/_/g, ' ') : 'UNAVAILABLE';
      el('pair').textContent = recognized ? detection.asset : 'Market unknown';
      el('market-type').textContent = recognized ? detection.market_type : 'UNKNOWN';
      el('detection').textContent = recognized ? 'UNVERIFIED' : (detection.status === 'STALE' ? 'STALE' : 'UNKNOWN');
      el('market-note').textContent = recognized ? 'Accessibility observation · unverified' : 'No current verified market';
      el('observed').textContent = recognized && typeof detection.observed_at === 'string' ? detection.observed_at : '—';
      // This UI deliberately never renders an actionable signal or unverified price.
      el('signal').textContent = 'WAIT';
      const reason = typeof status.reason === 'string' ? status.reason.slice(0, 120) : 'No verified price';
      const gateReport = status.gate_evaluation;
      const gateCount = gateReport && gateReport.decision === 'WAIT' && Array.isArray(gateReport.blocking_gates) && gateReport.blocking_gates.length <= 28
        ? gateReport.blocking_gates.length : null;
      const life = status.decision_lifecycle;
      const lifeState = life && ['WAIT', 'EXPIRED', 'INVALIDATED'].includes(life.state) ? life.state : null;
      el('reason').textContent = reason + (gateCount === null ? '' : ` · ${gateCount} critical gates blocking (evidence check only)`) +
        (lifeState === null ? '' : ` · WAIT decision: ${lifeState}`);
      el('updated').textContent = new Date().toLocaleTimeString();
    } catch (_) {
      if (!document.hidden && generation === visibilityGeneration) clearStatus('Bridge unavailable. Previous market has been cleared.');
    } finally {
      clearTimeout(timer); inflight = false;
      if (!document.hidden && generation !== visibilityGeneration) refresh();
    }
  }
  document.addEventListener('visibilitychange', () => {
    visibilityGeneration += 1;
    if (document.hidden) clearStatus('Dashboard in background; refresh required.');
    else refresh();
  });
  refresh();
  setInterval(() => { if (!document.hidden) refresh(); }, 3000);
})();
