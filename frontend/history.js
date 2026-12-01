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
  refresh();
  setInterval(refresh, 15000);
})();
