(() => {
  'use strict';
  const el = (id) => document.getElementById(id);
  let inflight = false;
  let visibilityGeneration = 0;
  // The fixed inventory is descriptive only. A reported PASS is not signal authorization.
  const gateLabels = Object.freeze({
    TARGET_APP_CHART:'অ্যাপ ও চার্ট শনাক্তকরণ', PAIR_VERIFIED:'পেয়ার যাচাই', TIMEFRAME_VERIFIED:'টাইমফ্রেম যাচাই',
    MARKET_CLASSIFICATION:'NORMAL/OTC শনাক্তকরণ', ENGINE_MATCH:'সঠিক মার্কেট ইঞ্জিন', SOURCE_QUALITY:'তথ্যের উৎস ও অনুমতি',
    DATA_FRESHNESS:'তথ্যের সতেজতা', SCREEN_CURRENT:'বর্তমান স্ক্রিন', EXTRACTION_QUALITY:'স্ক্রিন থেকে তথ্য সংগ্রহ',
    CANDLE_INTEGRITY:'ক্যান্ডেলের অখণ্ডতা', MISSING_DATA:'অনুপস্থিত তথ্য', SOURCE_SCREEN_CONFLICT:'উৎস ও স্ক্রিনের অমিল',
    PATTERN_EVIDENCE:'প্যাটার্ন প্রমাণ', PATTERN_CONFIRMATION:'প্যাটার্ন নিশ্চিতকরণ', STRUCTURE:'মার্কেট স্ট্রাকচার',
    REGIME:'মার্কেট অবস্থা', SUPPORT_RESISTANCE_RISK:'সাপোর্ট ও রেজিস্ট্যান্স ঝুঁকি', REJECTION_BREAKOUT:'রিজেকশন ও ব্রেকআউট',
    DIRECTIONAL_CONFLICT:'দিকসংক্রান্ত বিরোধ', OPPOSING_ZONE_RISK:'বিপরীত জোনের ঝুঁকি', ENTRY_TIMING:'এন্ট্রির সময়',
    SIGNAL_FRESHNESS:'সিগন্যালের সতেজতা', FINAL_RESCAN:'শেষবার পুনরায় যাচাই',
    FINAL_PRICE_CANDLE_REVALIDATION:'শেষ মূল্য ও ক্যান্ডেল যাচাই', INVALIDATION:'সিগন্যাল বাতিলের শর্ত',
    EXPIRY_TIMEFRAME:'মেয়াদ ও টাইমফ্রেম', OTC_CALIBRATION:'OTC ক্যালিব্রেশন', MODEL_ANALYSIS_REVISION:'বিশ্লেষণের বর্তমান সংস্করণ'
  });
  const gateIds = Object.keys(gateLabels);
  const statusLabels = Object.freeze({PASS:'PASS · অনুমোদন নয়', FAIL:'ব্যর্থ', UNKNOWN:'অজানা', NOT_APPLICABLE:'প্রযোজ্যতা অজানা/ব্লকিং'});
  function validatedGates(report) {
    if (!report || report.decision !== 'WAIT' || !Array.isArray(report.gates) || report.gates.length !== gateIds.length ||
        !Array.isArray(report.blocking_gates)) return null;
    const states = new Map();
    for (const gate of report.gates) {
      if (!gate || !Object.prototype.hasOwnProperty.call(gateLabels, gate.id) || states.has(gate.id) || gate.critical !== true ||
          !Object.prototype.hasOwnProperty.call(statusLabels, gate.status)) return null;
      states.set(gate.id, gate.status);
    }
    const blocked = gateIds.filter(id => states.get(id) !== 'PASS');
    if (report.blocking_gates.length !== blocked.length || new Set(report.blocking_gates).size !== blocked.length ||
        blocked.some(id => !report.blocking_gates.includes(id))) return null;
    return {states, blocked};
  }
  function clearStatus(message) {
    el('connection').classList.remove('online');
    el('connection').innerHTML = '<span class="dot"></span> OFFLINE';
    el('bridge').textContent = 'OFFLINE';
    el('scanner').textContent = 'UNAVAILABLE';
    el('screen-status').textContent = 'UNAVAILABLE';
    el('screen-pipeline').textContent = 'No current observation · WAIT';
    el('pair').textContent = 'Market unknown';
    el('market-type').textContent = 'UNKNOWN';
    el('detection').textContent = 'UNKNOWN';
    el('observed').textContent = '—';
    el('market-note').textContent = 'No current observation';
    el('feed').textContent = 'UNAVAILABLE';
    el('price').textContent = 'UNAVAILABLE';
    el('signal').textContent = 'WAIT';
    el('reason').textContent = message;
    el('gate-status').textContent = 'গেট তথ্য পাওয়া যায়নি · WAIT';
    el('gate-list').textContent = 'গেট তথ্য পাওয়া যায়নি।';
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
      const waitOnly = status.state === 'WAIT' && status.signal === 'WAIT';
      const recognized = detection.status === 'UNVERIFIED' && typeof detection.asset === 'string' && detection.asset.length <= 16 && ['NORMAL','OTC'].includes(detection.market_type);
      el('connection').classList.add('online');
      el('connection').innerHTML = '<span class="dot"></span> CONNECTED';
      el('bridge').textContent = 'CONNECTED';
      const scan = status.scanner && typeof status.scanner.status === 'string' ? status.scanner.status : 'UNAVAILABLE';
      const knownScanStates = ['UNREPORTED', 'SCAN_STOPPED', 'SCAN_INTERRUPTED', 'SCREEN_LOCKED', 'SCREEN_UNAVAILABLE',
        'TARGET_NOT_FOREGROUND', 'SETTINGS_REQUIRED', 'RESYNC_REQUIRED', 'HEADER_UNAVAILABLE', 'MARKET_NOT_DETECTED',
        'HEADER_OBSERVED_UNVERIFIED', 'STALE', 'UNAVAILABLE'];
      el('scanner').textContent = knownScanStates.includes(scan) ? scan.replace(/_/g, ' ') : 'UNAVAILABLE';
      const screen = status.screen_diagnostic;
      const screenStates = ['PARTIAL', 'MISSING', 'INVALID', 'BLANK_FRAME', 'UNCHANGED_UNVERIFIED'];
      const validScreen = waitOnly && recognized && detection.market_type === 'NORMAL' && screen && screen.classification === 'CLIENT_CLAIM' && screen.decision === 'WAIT' &&
        screenStates.includes(screen.geometry_status) && Number.isSafeInteger(screen.frame_id) && screen.frame_id > 0 &&
        Number.isSafeInteger(screen.candidates) && screen.candidates >= 0 && screen.candidates <= 128 &&
        ((screen.geometry_status === 'PARTIAL') === (screen.candidates > 0)) &&
        (screen.observed_at === undefined || (Number.isFinite(screen.observed_at) && Number.isFinite(screen.expires_at) &&
          Date.now() / 1000 >= screen.observed_at && Date.now() / 1000 <= screen.expires_at && Date.now() / 1000 - screen.observed_at <= 6));
      el('screen-status').textContent = validScreen ? `${screen.geometry_status.replace(/_/g, ' ')} · UNVERIFIED` : 'UNAVAILABLE';
      // Status reads contain metadata only: never infer candle/scale/closure or
      // show a prior single-frame result as current research. No server field
      // can promote a claim to verified or produce a directional signal.
      const chart = validScreen && screen.chart_context;
      const scopedClaim = chart && chart.status === 'CLAIM_UNVERIFIED' && chart.decision === 'WAIT' && chart.account === 'UNKNOWN';
      const geometry = validScreen && screen.geometry_tracking;
      const geometryReasons = {
        FIRST_DELIVERED_FRAME:'first delivered frame; continuity UNKNOWN',
        CONSECUTIVE_CLIENT_CLAIMS:'consecutive unverified client claims',
        DELIVERY_GAP:'delivery gap; continuity reset',
        SEGMENT_OR_CONTEXT_CHANGED:'segment or context changed; continuity reset',
      };
      const validGeometry = geometry && geometry.status === 'UNANCHORED' && geometry.validation === 'CLIENT_CLAIM' &&
        geometry.decision === 'WAIT' && geometry.identity === 'UNKNOWN' && geometry.closure === 'UNKNOWN' &&
        geometry.frame_id === screen.frame_id && Number.isSafeInteger(geometry.delivered_samples) &&
        geometry.delivered_samples >= 1 && geometry.delivered_samples <= 1000000 &&
        Object.prototype.hasOwnProperty.call(geometryReasons, geometry.reason) &&
        ((geometry.reason === 'CONSECUTIVE_CLIENT_CLAIMS') === (geometry.delivered_samples >= 2));
      const eligibility = validScreen && screen.research_eligibility;
      const blocked = eligibility && eligibility.frame_id === screen.frame_id && eligibility.validation === 'UNVERIFIED' &&
        eligibility.decision === 'BLOCK' && eligibility.identity === 'UNKNOWN' && eligibility.closure === 'UNKNOWN' &&
        eligibility.timeframe === 'UNKNOWN' && eligibility.indicators?.status === 'BLOCK' &&
        eligibility.indicators?.reason === 'NO_VALIDATED_CLOSED_CANDLE_SERIES' &&
        eligibility.pattern_lifecycle?.status === 'BLOCK' && eligibility.zones?.status === 'BLOCK' &&
        eligibility.multi_timeframe?.status === 'BLOCK' && eligibility.multi_timeframe?.reason === 'NO_INDEPENDENT_TIMEFRAME_METADATA' &&
        eligibility.history?.status === 'BLOCK' && eligibility.history?.reason === 'UNVERIFIED_SCREEN_OBSERVATION';
      const stages = blocked && eligibility.evidence_stages;
      const stageBlocked = stages && stages.visual_observation === 'CLIENT_CLAIM' &&
        ['UNKNOWN','SCHEMA_CHECKED_UNVERIFIED'].includes(stages.parsed_candidate) &&
        ['validated_candidate','independently_supported_candle','closed_candle','research_eligible_candle'].every(k => stages[k] === 'BLOCK') &&
        ['account_identity','instrument_identity','timeframe','market_time','chronology','ohlc_provenance','closure','feed_freshness','missing_observations'].every(k => stages[k] === 'UNKNOWN') &&
        stages.market_classification === 'UNVERIFIED_CLAIM';
      const series = validScreen && screen.candidate_series;
      const evidence = blocked && eligibility.candidate_validation;
      const validSeries = validGeometry && series && series.status === 'UNANCHORED' && series.classification === 'VISUAL_SLOT_CLAIMS' &&
        series.frame_id === screen.frame_id && series.segment_id === geometry.segment_id && series.decision === 'BLOCK' &&
        series.ordering === 'VISUAL_ONLY_UNVERIFIED' && series.candidate_count === screen.candidates &&
        series.observation_count === geometry.delivered_samples && Array.isArray(series.candidates) &&
        series.candidates.length === Math.min(series.candidate_count, 8) &&
        series.candidates.every(c => c && c.identity === 'UNKNOWN' && c.timestamp === 'UNKNOWN' && c.closure === 'UNKNOWN' && c.eligibility === 'BLOCK') &&
        evidence && evidence.status === 'BLOCK' && evidence.reason === 'INDEPENDENT_CANDLE_EVIDENCE_UNAVAILABLE' &&
        evidence.identity === 'UNKNOWN' && evidence.candle_time === 'UNKNOWN' && evidence.timeframe === 'UNKNOWN' && evidence.closure === 'UNKNOWN';
      const unavailableReasons = {NO_OBSERVATION:'no observation', AWAITING_FRAME:'awaiting frame',
        MARKET_REVISION_CHANGED:'market observation changed', INVALID_CLAIM:'invalid frame claim',
        STALE_OR_REPLAYED_FRAME:'stale or replayed frame', CHART_CONTEXT_CHANGED:'chart context changed',
        INVALID_ASSOCIATION:'invalid geometry association', INVALID_ESTIMATE:'invalid estimate',
        STOPPED_OR_RETIRED:'capture stopped or retired', LEASE_STALE_OR_REVOKED:'lease stale or revoked', FRAME_STALE:'frame stale'};
      const unavailable = waitOnly && recognized && detection.market_type === 'NORMAL' && screen &&
        screen.status === 'UNAVAILABLE' && screen.decision === 'WAIT' &&
        Object.prototype.hasOwnProperty.call(unavailableReasons, screen.reason) ? unavailableReasons[screen.reason] : null;
      el('screen-pipeline').textContent = validScreen
        ? `Frame ${screen.frame_id} · ${scopedClaim ? 'chart/timeframe claim unverified' : 'chart/timeframe UNKNOWN'} · candle/scale/closure UNKNOWN · live history BLOCKED` +
          (validGeometry ? ` · geometry: ${geometryReasons[geometry.reason]} (${geometry.delivered_samples} delivered)` : ' · geometry continuity UNKNOWN') +
          (validSeries ? ` · ${series.candidate_count} visual-slot claims, ${series.observation_count} observations; market chronology UNKNOWN · candle time/closure UNKNOWN · scale/OHLC unverified · feed freshness UNKNOWN` : ' · candidate series UNKNOWN') +
          (blocked ? ' · indicators/zones BLOCK: no validated closed series · MTF BLOCK: timeframe not independently established' : ' · research eligibility UNKNOWN') +
          (stageBlocked ? ' · visual claim only; validated/independent/closed/research-eligible candle BLOCK · account, market time and feed freshness UNKNOWN' : ' · candle evidence stages UNKNOWN')
        : 'No current observation · WAIT' + (unavailable ? ` · ${unavailable}` :
          (waitOnly && recognized && detection.market_type === 'NORMAL' && screen && screen.classification === 'CLIENT_CLAIM' &&
            Number.isFinite(screen.expires_at) && Date.now() / 1000 > screen.expires_at ? ' · frame stale' : ''));
      el('pair').textContent = recognized ? detection.asset : 'Market unknown';
      el('market-type').textContent = recognized ? detection.market_type : 'UNKNOWN';
      el('detection').textContent = recognized ? 'UNVERIFIED' : (detection.status === 'STALE' ? 'STALE' : 'UNKNOWN');
      el('market-note').textContent = recognized ? 'Accessibility observation · unverified' : 'No current verified market';
      el('observed').textContent = recognized && typeof detection.observed_at === 'string' ? detection.observed_at : '—';
      // This UI deliberately never renders an actionable signal or unverified price.
      el('signal').textContent = 'WAIT';
      const reason = typeof status.reason === 'string' ? status.reason.slice(0, 120) : 'No verified price';
      const gates = waitOnly ? validatedGates(status.gate_evaluation) : null;
      const gateCount = gates === null ? null : gates.blocked.length;
      const k3 = waitOnly && status.k3 && status.k3.status === 'BLOCKED' && status.k3.decision === 'WAIT' &&
        status.k3.performed === false && Array.isArray(status.k3.reasons) &&
        ['NO_TRUSTED_FRESH_SOURCE','NO_VERIFIED_CLOSED_CANDLE','NO_CANDIDATE_BOUND_FINAL_ACQUISITION'].every(r => status.k3.reasons.includes(r));
      const sourceBlocked = waitOnly && status.live_source && status.live_source.state === 'BLOCKED' &&
        status.live_source.decision === 'WAIT' && status.live_source.configured_sources === 0;
      const storage = status.live_evidence_storage;
      const storeNote = waitOnly && storage && storage.decision === 'WAIT' && storage.state === 'BLOCKED' &&
        storage.reason === 'NO_APPROVED_VERIFIED_ISSUER' && storage.candles === 0 && storage.corrections === 0
        ? ' · live store prepared EMPTY, writes BLOCKED' :
        waitOnly && storage && storage.decision === 'WAIT' && storage.reason === 'LIVE_STORE_UNAVAILABLE_OR_CORRUPT'
          ? ' · live store unavailable/corrupt, BLOCKED' : ' · live store disabled or unavailable';
      el('gate-status').textContent = (gates === null ? 'অসম্পূর্ণ বা অবৈধ গেট তথ্য · WAIT' :
        `${gateCount}টি শর্ত ব্লক করছে · সিগন্যাল WAIT`) +
        (k3 ? ' · K3 BLOCKED: no trusted fresh source or verified closed candle; no candidate-bound final acquisition · confirmation BLOCKED' : ' · K3 UNKNOWN · WAIT') +
        (sourceBlocked ? ' · no approved live source' : ' · live source UNKNOWN') + storeNote;
      el('gate-list').textContent = gates === null ? 'সব শর্ত নির্ভরযোগ্যভাবে পাওয়া যায়নি।' :
        gateIds.map(id => `${gateLabels[id]} (${id}): ${statusLabels[gates.states.get(id)]}`).join('\n');
      const life = status.decision_lifecycle;
      const lifeState = waitOnly && life && life.signal === 'WAIT' && ['WAIT', 'EXPIRED', 'INVALIDATED'].includes(life.state) ? life.state : null;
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
