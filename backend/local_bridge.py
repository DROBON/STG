#!/usr/bin/env python3
"""Phone-local, WAIT-only bridge. No feed, broker price, strategy, or trades.

This is a small replacement for the unavailable earlier backend, not the former
analysis engine. It listens only on IPv4 loopback and requires a bearer token and
TLS. Market observations remain unverified and are kept in memory briefly.
"""
import argparse
import csv
import datetime as dt
from decimal import localcontext
import hmac
import json
import math
from pathlib import Path
import re
import secrets
import sqlite3
import ssl
import sys
import threading
import time
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

if __package__:
    from .evidence_provenance import LiveEvidenceLedger
    from .decision_lifecycle import WaitDecisionLifecycle
    from .candle_intelligence import ScreenCandleTracker, price as screen_price, patterns as candle_patterns
    from .screen_research_eligibility import screen_research_eligibility
    from .candle_adapters import eligible_live_analysis
    from .live_k3 import LiveK3Coordinator
else:
    from evidence_provenance import LiveEvidenceLedger
    from decision_lifecycle import WaitDecisionLifecycle
    from candle_intelligence import ScreenCandleTracker, price as screen_price, patterns as candle_patterns
    from screen_research_eligibility import screen_research_eligibility
    from candle_adapters import eligible_live_analysis
    from live_k3 import LiveK3Coordinator

PAIR = re.compile(r"^[A-Z]{3}/[A-Z]{3,4}$")
MAX_BODY = 2048
TTL = 15
SESSION_TTL = 900
MAX_CLIENTS = 32
SCAN_STATUSES = frozenset({'UNREPORTED', 'SCAN_STOPPED', 'SCAN_INTERRUPTED', 'SCREEN_LOCKED',
                           'SCREEN_UNAVAILABLE', 'TARGET_NOT_FOREGROUND', 'SETTINGS_REQUIRED',
                           'RESYNC_REQUIRED', 'HEADER_UNAVAILABLE', 'MARKET_NOT_DETECTED',
                           'HEADER_OBSERVED_UNVERIFIED'})
FRONTEND = Path(__file__).resolve().parent.parent / 'frontend'
EVENT_FIELDS = frozenset(('asset', 'market_type', 'timestamp', 'confidence', 'source', 'quotex_foreground', 'status', 'scan_status'))


def unique_json_object(pairs):
    """Reject ambiguous duplicate keys rather than silently choosing a value."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


class State:
    def __init__(self, history=None, decision_history=None, screen_history=None):
        self.lock = threading.Lock()
        self.event = None
        self.event_invalid = False  # Expiry/clock rollback cannot revive a revision.
        self.last_timestamp = 0.0
        self.generation = 0
        self.observation_revision = 0  # Every accepted event invalidates earlier evidence, including same-market refreshes.
        self.evidence_ledger = LiveEvidenceLedger(TTL)
        # No source or candidate issuer exists and no client route can issue K3 tickets.
        self.live_k3 = LiveK3Coordinator()
        self.decisions = WaitDecisionLifecycle(TTL, decision_history)
        self._instance = secrets.token_hex(16)  # Old jobs cannot match a replacement State.
        self.history = history
        self.history_error = False
        self.screen_history = screen_history
        self.screen_history_error = False
        self.screen_lease = None  # In-memory, revocable, client-claimed metadata only.
        self.screen_unavailable_reason = 'NO_OBSERVATION'
        self.screen_last_at = None  # Across lease restarts for the same observation revision.

    def _record_screen(self, lease, state, reason, now):
        # Only a separately enabled local diagnostic database. Never OHLC,
        # candle/segment references, OCR text, pixels or authenticated account.
        if self.screen_history is None or lease is None:
            return
        try:
            self.screen_history.record(now, lease['asset'], lease['market_type'], state, reason)
            self.screen_history_error = False
        except (sqlite3.Error, OSError, ValueError):
            self.screen_history_error = True

    def update(self, event, now=None):
        now = time.time() if now is None else now
        if not isinstance(event, dict) or set(event) - EVENT_FIELDS:
            raise ValueError('invalid event')
        stamp = event.get('timestamp')
        try:
            if not isinstance(stamp, str) or len(stamp) > 40:
                raise ValueError('invalid timestamp')
            parsed = dt.datetime.fromisoformat(stamp.replace('Z', '+00:00'))
            if parsed.tzinfo is None:
                raise ValueError('missing timezone')
            timestamp = parsed.timestamp()
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError('invalid timestamp') from exc
        # Never let future data poison the watermark.
        if not math.isfinite(timestamp) or timestamp > now + 5 or timestamp < now - TTL:
            raise ValueError('stale or future event')
        confidence = event.get('confidence')
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise ValueError('invalid confidence')
        if event.get('source') != 'ACCESSIBILITY' or not isinstance(event.get('quotex_foreground'), bool):
            raise ValueError('invalid source')
        scan_status = event.get('scan_status', 'UNREPORTED')
        if not isinstance(scan_status, str) or scan_status not in SCAN_STATUSES:
            raise ValueError('invalid scan status')
        asset, market_type = event.get('asset'), event.get('market_type')
        recognized = (event['quotex_foreground'] and event.get('status') == 'DETECTED' and
                      isinstance(asset, str) and bool(PAIR.fullmatch(asset)) and market_type in ('NORMAL', 'OTC') and
                      scan_status in ('UNREPORTED', 'HEADER_OBSERVED_UNVERIFIED'))
        if not recognized:
            asset, market_type = '', 'UNKNOWN'
            if scan_status == 'HEADER_OBSERVED_UNVERIFIED':
                scan_status = 'MARKET_NOT_DETECTED'
        with self.lock:
            if timestamp < self.last_timestamp:
                raise ValueError('out-of-order event')
            previous = (self.event['asset'], self.event['market_type']) if self.event else ('', 'UNKNOWN')
            # Equal timestamps cannot establish which contradictory observation is newer.
            # Clear instead of letting a delayed event restore the previous market.
            if self.event and timestamp == self.last_timestamp and previous != (asset, market_type):
                asset, market_type, recognized, scan_status = '', 'UNKNOWN', False, 'RESYNC_REQUIRED'
            expired = bool(self.event and (self.event_invalid or not -5 <= now - self.event['timestamp'] <= TTL))
            # An equal-timestamp replay cannot resurrect an invalidated observation.
            if self.event is None or timestamp > self.last_timestamp:
                self.event_invalid = False
            self.last_timestamp = timestamp
            changed = previous != (asset, market_type) or bool(expired and asset)
            if changed:
                self.generation += 1
            self.event = {'asset': asset, 'market_type': market_type, 'timestamp': timestamp,
                          'scan_status': scan_status, 'confidence': confidence if recognized else 0.0}
            self.observation_revision += 1
            if self.screen_lease is not None:
                self._record_screen(self.screen_lease, 'UNAVAILABLE', 'MARKET_REVISION_CHANGED', now)
                self.screen_unavailable_reason = 'MARKET_REVISION_CHANGED'
            self.screen_lease = None  # Every accepted header observation revokes prior frames.
            self.screen_last_at = None
            self.evidence_ledger.record_client_claim(claimed_at=timestamp, acquired_at=now, asset=asset,
                                                     market_type=market_type, generation=self.generation,
                                                     revision=self.observation_revision)
            if changed and self.history is not None:
                try:
                    self.history.record(timestamp, asset, market_type, now)
                    self.history_error = False
                except (sqlite3.Error, OSError):
                    self.history_error = True  # No raw exception or sensitive input is logged.
            return self._status(now)

    def start_screen(self, request, now=None):
        """Issue a short-lived lease for metadata, never a trusted frame source."""
        now = time.time() if now is None else now
        if (not isinstance(request, dict) or set(request) != {'instance','revision'} or
                not isinstance(request['instance'], str) or type(request['revision']) is not int):
            raise ValueError('invalid screen start')
        with self.lock:
            event = self.event
            if (request['instance'] != self._instance or request['revision'] != self.observation_revision or
                    event is None or not event['asset'] or event['market_type'] != 'NORMAL' or not 0 <= now - event['timestamp'] <= TTL or
                    self.evidence_ledger.evaluate(now=now, generation=self.generation, revision=self.observation_revision)['provenance_status'] != 'CLIENT_CLAIM'):
                raise ValueError('market observation unavailable or changed')
            self.screen_unavailable_reason = 'AWAITING_FRAME'
            self.screen_lease = {'id':secrets.token_hex(16), 'revision':self.observation_revision,
                                 'generation':self.generation, 'asset':event['asset'], 'market_type':event['market_type'],
                                 'issued_at':now, 'expires_at':min(now + TTL, event['timestamp'] + TTL),
                                 'last_id':0, 'last_at':None, 'frame':None, 'rescan':None,
                                 'period_claim':None, 'chart_session_claim':None,
                                 'tracker':ScreenCandleTracker(event['asset'], event['market_type'], None, 6)}
            return {'lease':self.screen_lease['id'], 'expires_at':self.screen_lease['expires_at'], 'state':'WAIT'}

    def screen_frame(self, request, now=None):
        now = time.time() if now is None else now
        keys = {'lease','frame_id','observed_at_ms','geometry_status','candidates','ocr_status'}
        estimate = request.get('estimate') if isinstance(request, dict) else None
        invalid_estimate = False
        if isinstance(request, dict) and 'estimate' in request:
            try:
                if (not isinstance(estimate, dict) or set(estimate) != {'open','high','low','close'} or
                        request.get('geometry_status') != 'PARTIAL' or
                        request.get('ocr_status') in ('OCR_UNKNOWN', 'OCR_FAILED') or
                        any(not isinstance(estimate[k], str) for k in ('open','high','low','close'))):
                    raise ValueError('invalid screen estimate')
                op, hi, lo, close = (screen_price(estimate[k]) for k in ('open','high','low','close'))
                if hi < max(op, lo, close) or lo > min(op, hi, close):
                    raise ValueError('invalid screen estimate')
            except (ValueError, TypeError, KeyError, ArithmeticError):
                invalid_estimate = True
        has_estimate_source = isinstance(request, dict) and 'estimate_source' in request
        estimate_source = request.get('estimate_source') if has_estimate_source else 'USER_SCALE_UNVERIFIED'
        invalid_estimate_source = has_estimate_source and (
            estimate is None or estimate_source not in ('USER_SCALE_UNVERIFIED', 'OCR_AXIS_UNVERIFIED'))
        has_timeframe = isinstance(request, dict) and 'timeframe_seconds' in request
        timeframe = request.get('timeframe_seconds') if has_timeframe else None
        invalid_timeframe = has_timeframe and (type(timeframe) is not int or timeframe not in (60, 180, 300, 900, 1800, 3600, 14400) or
                                                request.get('geometry_status') != 'PARTIAL')
        has_chart_session = isinstance(request, dict) and 'chart_session' in request
        chart_session = request.get('chart_session') if has_chart_session else None
        invalid_session = has_chart_session and (not has_timeframe or not isinstance(chart_session, str) or
                          re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}', chart_session) is None)
        association = request.get('geometry_association') if isinstance(request, dict) else None
        has_association = isinstance(request, dict) and 'geometry_association' in request
        invalid_association = has_association and (
            not isinstance(association, dict) or
            set(association) != {'frame_id', 'segment_id', 'capture_generation', 'elapsed_ms', 'samples'} or
            type(association.get('frame_id')) is not int or association.get('frame_id') != request.get('frame_id') or
            request.get('geometry_status') != 'PARTIAL' or request.get('ocr_status') in ('OCR_UNKNOWN', 'OCR_FAILED'))
        if (not isinstance(request, dict) or not keys <= set(request) <= keys | {'estimate', 'estimate_source', 'timeframe_seconds', 'chart_session', 'geometry_association'} or
                invalid_estimate or invalid_estimate_source or invalid_timeframe or invalid_session or invalid_association or
                not isinstance(request['lease'], str) or re.fullmatch(r'[0-9a-f]{32}', request['lease']) is None or
                type(request['frame_id']) is not int or not 1 <= request['frame_id'] <= 2**53 or
                type(request['observed_at_ms']) is not int or not 0 < request['observed_at_ms'] <= 2**53 or
                request['geometry_status'] not in ('PARTIAL','MISSING','INVALID','BLANK_FRAME','UNCHANGED_UNVERIFIED') or
                type(request['candidates']) is not int or not 0 <= request['candidates'] <= 128 or
                (request['geometry_status'] == 'PARTIAL') != (request['candidates'] > 0) or
                request['ocr_status'] not in ('DISABLED','NOT_SAMPLED','OCR_ESTIMATE','OCR_UNKNOWN','OCR_FAILED')):
            # A malformed claim for the active lease must not leave prior screen
            # evidence visible. No arbitrary client may revoke another lease.
            lease_id = request.get('lease') if isinstance(request, dict) else None
            if isinstance(lease_id, str) and re.fullmatch(r'[0-9a-f]{32}', lease_id):
                with self.lock:
                    if self.screen_lease and hmac.compare_digest(self.screen_lease['id'], lease_id):
                        self._record_screen(self.screen_lease, 'UNAVAILABLE', 'INVALID_CLAIM', now)
                        self.screen_lease = None
                        self.screen_unavailable_reason = 'INVALID_CLAIM'
            raise ValueError('invalid screen claim')
        observed_at = request['observed_at_ms'] / 1000.0
        with self.lock:
            lease = self.screen_lease
            if lease is None or not hmac.compare_digest(lease['id'], request['lease']):
                raise ValueError('screen lease unavailable')
            event = self.event
            if (lease['revision'] != self.observation_revision or lease['generation'] != self.generation or
                    event is None or (event['asset'], event['market_type']) != (lease['asset'], lease['market_type']) or
                    not 0 <= now - event['timestamp'] <= TTL or not lease['issued_at'] <= now <= lease['expires_at'] or
                    observed_at < event['timestamp'] or not 0 <= now - observed_at <= 6 or request['frame_id'] <= lease['last_id'] or
                    (self.screen_last_at is not None and observed_at <= self.screen_last_at) or
                    (lease['last_at'] is not None and observed_at <= lease['last_at'])):
                self._record_screen(lease, 'UNAVAILABLE', 'STALE_OR_REPLAYED_FRAME', now)
                self.screen_lease = None
                self.screen_unavailable_reason = 'STALE_OR_REPLAYED_FRAME'
                raise ValueError('stale or replayed screen claim')
            # Bind only unverified claims to this revocable lease. Any change
            # breaks continuity instead of mixing timeframes or chart sessions.
            if ((has_timeframe and lease['period_claim'] is not None and timeframe != lease['period_claim']) or
                    (has_chart_session and lease['chart_session_claim'] is not None and chart_session != lease['chart_session_claim'])):
                self._record_screen(lease, 'UNAVAILABLE', 'CHART_CONTEXT_CHANGED', now)
                self.screen_lease = None
                self.screen_unavailable_reason = 'CHART_CONTEXT_CHANGED'
                raise ValueError('screen chart context changed; new lease required')
            if has_timeframe: lease['period_claim'] = timeframe
            if has_chart_session: lease['chart_session_claim'] = chart_session
            lease['last_id'], lease['last_at'] = request['frame_id'], observed_at
            self.screen_last_at = observed_at
            # A diagnostic ticket may not cross a scoped/unknown transition,
            # including an intervening frame, even if the old claim reappears.
            # No claim on a frame is not evidence that the chart stayed put.
            ticket = lease['rescan']
            current_scope = chart_session if has_chart_session else None
            if (request['geometry_status'] != 'PARTIAL' or request['ocr_status'] in ('OCR_UNKNOWN', 'OCR_FAILED') or
                    (ticket is not None and ticket['chart_session_claim'] != current_scope)):
                lease['rescan'] = None
            tracker = lease['tracker']
            if lease['frame'] and now > lease['frame']['expires_at']:
                self._record_screen(lease, 'UNAVAILABLE', 'FRAME_STALE', now)
                tracker.reset_geometry()
                lease['rescan'] = None
            geometry_tracking = {'status':'UNKNOWN', 'reason':'NO_ASSOCIATION_CLAIM', 'decision':'WAIT'}
            if has_association:
                geometry_tracking = tracker.observe_geometry({
                    **association, 'observed_at':dt.datetime.fromtimestamp(observed_at, dt.timezone.utc).isoformat(),
                    'asset':lease['asset'], 'market_type':lease['market_type'], 'candidates':request['candidates'],
                    'chart_session':current_scope}, dt.datetime.fromtimestamp(now, dt.timezone.utc).isoformat())
                if geometry_tracking['status'] == 'INVALID':
                    self._record_screen(lease, 'UNAVAILABLE', 'INVALID_ASSOCIATION', now)
                    self.screen_lease = None
                    self.screen_unavailable_reason = 'INVALID_ASSOCIATION'
                    raise ValueError('invalid geometry association')
                if geometry_tracking['reason'] != 'CONSECUTIVE_CLIENT_CLAIMS':
                    lease['rescan'] = None
            else:
                if tracker.geometry is not None:
                    lease['rescan'] = None
                tracker.reset_geometry()  # Legacy, missing or unsafe frame cannot bridge a segment.
            candidates = tracker.candidate_series()
            eligibility = screen_research_eligibility(request['frame_id'], geometry_tracking, estimate is not None, candidates,
                                                        estimate_source=estimate_source if estimate is not None else None)
            lease['frame'] = {'frame_id':request['frame_id'], 'observed_at':observed_at, 'acquired_at':now,
                              'expires_at':min(observed_at + 6, lease['expires_at']),
                              'geometry_status':request['geometry_status'], 'candidates':request['candidates'],
                              'ocr_status':request['ocr_status'], 'estimate_processed':estimate is not None,
                              'timeframe_processed':has_timeframe, 'geometry_tracking':geometry_tracking,
                              'candidate_series':candidates, 'research_eligibility':eligibility,
                              'chart_context':({'status':'CLAIM_UNVERIFIED', 'session_claim':chart_session,
                                                'asset_claim':lease['asset'], 'market_type_claim':lease['market_type'],
                                                'period_seconds_claim':timeframe, 'account':'UNKNOWN', 'decision':'WAIT'}
                                               if has_chart_session else {'status':'UNKNOWN', 'decision':'WAIT'})}
            # The unanchored tracker retains only watermarks, never prices; no
            # candle identity, interval or closure is invented from frame time.
            tracker_evidence = None
            live_research = None
            if estimate is not None and eligibility['exploratory_shape'] == 'RESPONSE_ONLY':
                tracker_frame = {'frame_id':request['frame_id'],
                                 'observed_at':dt.datetime.fromtimestamp(observed_at, dt.timezone.utc).isoformat(),
                                 'asset':lease['asset'], 'market_type':lease['market_type'], **estimate}
                track, tracker_evidence = lease['tracker'].observe_unanchored(
                    tracker_frame, dt.datetime.fromtimestamp(now, dt.timezone.utc).isoformat())
                if track['status'] != 'UNANCHORED' or tracker_evidence is None:
                    self._record_screen(lease, 'UNAVAILABLE', 'INVALID_ESTIMATE', now)
                    self.screen_lease = None
                    self.screen_unavailable_reason = 'INVALID_ESTIMATE'
                    raise ValueError('invalid screen estimate')
                # A single screen estimate can support only single-candle shape
                # research. It is not a time series, indicator input, closed
                # candle, trading signal, or independently verified chart.
                with localcontext() as ctx:
                    ctx.prec = 60
                    bar = {k:screen_price(estimate[name]) for k, name in
                           (('o','open'), ('h','high'), ('l','low'), ('c','close'))}
                    shapes = candle_patterns(bar, [])
                live_research = {'status':'SINGLE_FRAME_UNVERIFIED', 'frame_id':request['frame_id'],
                                 'source':'SCREEN_ESTIMATED', 'identity':'UNKNOWN', 'closure':'UNKNOWN',
                                 'confirmation':'UNCONFIRMED', 'decision':'BLOCK',
                                 'shapes':[shape['name'] for shape in shapes],
                                 'indicators':'UNKNOWN', 'zones':'UNKNOWN', 'multi_timeframe':'UNKNOWN',
                                 'input_context':{'frame_id':request['frame_id'], 'observed_at_ms':request['observed_at_ms'],
                                    'observation_revision':lease['revision'], 'market_generation':lease['generation'],
                                    'capture_generation':association['capture_generation'] if has_association else None,
                                    'asset_claim':lease['asset'], 'market_type_claim':lease['market_type'],
                                    'timeframe_seconds_claim':timeframe if has_timeframe else None,
                                    'validation':'UNVERIFIED', 'scale_source_claim':estimate_source, 'candle_ref':None,
                                    'visual_slot_ref':candidates['candidates'][-1]['ref'] if candidates['status'] == 'UNANCHORED' else None,
                                    'closure':'UNKNOWN'}}
            if geometry_tracking['status'] == 'UNANCHORED':
                self._record_screen(lease, 'UNANCHORED', geometry_tracking['reason'], now)
            else:
                self._record_screen(lease, 'UNKNOWN', 'INVALID_GEOMETRY' if request['geometry_status'] != 'PARTIAL' else 'NO_ASSOCIATION_CLAIM', now)
            # Evidence, shapes and OHLC exist only in this response; a later
            # status read cannot revive them or append them to historical data.
            return self._status(now, tracker_evidence=tracker_evidence, timeframe_claim=timeframe,
                                live_research=live_research)

    def start_screen_rescan(self, request, now=None):
        """Start a revocable, diagnostic-only fresh-frame recheck; never authorize signals."""
        now = time.time() if now is None else now
        if (not isinstance(request, dict) or set(request) != {'lease', 'frame_id'} or
                not isinstance(request['lease'], str) or re.fullmatch(r'[0-9a-f]{32}', request['lease']) is None or
                type(request['frame_id']) is not int or not 1 <= request['frame_id'] <= 2**53):
            raise ValueError('invalid rescan request')
        with self.lock:
            self._status(now)  # Applies expiry and clock-rollback invalidation under the same lock.
            lease = self.screen_lease
            if (lease is None or not hmac.compare_digest(lease['id'], request['lease']) or
                    lease['frame'] is None or lease['frame']['frame_id'] != request['frame_id'] or
                    lease['frame']['geometry_status'] != 'PARTIAL' or
                    lease['frame']['ocr_status'] in ('OCR_UNKNOWN', 'OCR_FAILED')):
                raise ValueError('rescan baseline unavailable')
            token = secrets.token_hex(16)
            context = lease['frame']['chart_context']
            lease['rescan'] = {'id':token, 'frame_id':request['frame_id'],
                               'observed_at':lease['frame']['observed_at'], 'issued_at':now,
                               'chart_session_claim':context.get('session_claim'),
                               'expires_at':min(now + 5, lease['frame']['expires_at'], lease['expires_at'])}
            return {'rescan':token, 'state':'WAIT', 'classification':'CLIENT_CLAIM'}

    def finish_screen_rescan(self, request, now=None):
        """Consume a ticket and atomically re-evaluate the latest frame, still WAIT-only.

        The client-claimed acquisition time must be strictly after ticket issue,
        not just after the baseline; this rejects delayed pre-ticket frames. The
        client clock remains untrusted, so this cannot independently establish
        freshness or verify geometry, OCR, scale, timeframe, closure or source.
        It is not K3 signal authorization. A ticket cannot cross a revoked lease.
        """
        now = time.time() if now is None else now
        if (not isinstance(request, dict) or set(request) != {'lease', 'rescan', 'frame_id'} or
                not isinstance(request['lease'], str) or re.fullmatch(r'[0-9a-f]{32}', request['lease']) is None or
                not isinstance(request['rescan'], str) or re.fullmatch(r'[0-9a-f]{32}', request['rescan']) is None or
                type(request['frame_id']) is not int or not 1 <= request['frame_id'] <= 2**53):
            raise ValueError('invalid rescan request')
        with self.lock:
            self._status(now)
            lease = self.screen_lease
            if (lease is None or not hmac.compare_digest(lease['id'], request['lease']) or
                    lease['rescan'] is None or not hmac.compare_digest(lease['rescan']['id'], request['rescan'])):
                raise ValueError('rescan unavailable')
            ticket, lease['rescan'] = lease['rescan'], None  # One attempt, including failed attempts.
            current = lease['frame']
            if (not ticket['issued_at'] <= now <= ticket['expires_at'] or current is None or
                    current['geometry_status'] != 'PARTIAL' or current['frame_id'] != request['frame_id'] or
                    current['frame_id'] <= ticket['frame_id'] or current['observed_at'] <= ticket['observed_at'] or
                    current['observed_at'] <= ticket['issued_at']):
                raise ValueError('rescan stale, changed or incomplete')
            # State.lock covers comparison, all-gate evaluation and response snapshot.
            status = self._status(now, rescan_frame=current['frame_id'])
            return {'state':'WAIT', 'classification':'CLIENT_CLAIM', 'baseline_frame_id':ticket['frame_id'],
                    'frame_id':current['frame_id'], 'status':status,
                    'reason':'Fresh client frame re-evaluated; source, geometry, timeframe and candle closure remain unverified.'}

    def stop_screen(self, request):
        if (not isinstance(request, dict) or set(request) != {'lease'} or not isinstance(request['lease'], str) or
                re.fullmatch(r'[0-9a-f]{32}', request['lease']) is None):
            raise ValueError('invalid screen stop')
        with self.lock:
            if self.screen_lease and hmac.compare_digest(self.screen_lease['id'], request['lease']):
                self._record_screen(self.screen_lease, 'UNAVAILABLE', 'STOPPED_OR_RETIRED', time.time())
                self.screen_lease = None
                self.screen_unavailable_reason = 'STOPPED_OR_RETIRED'
        return {'state':'WAIT'}

    def capture_observation(self, now=None):
        """Capture an unverified identity for future asynchronous work, never a signal."""
        now = time.time() if now is None else now
        with self.lock:
            status = self._status(now)
            detection = status['detection']
            if detection['status'] != 'UNVERIFIED':
                return None
            return (self._instance, self.generation, self.observation_revision, detection['asset'], detection['market_type'])

    def observation_is_current(self, observation, now=None):
        """Reject work captured before a switch or expiry, including ABA switches.

        This is only a concurrency primitive. A match does not verify the app,
        data source, broker-price compatibility, or authorize a signal.
        """
        now = time.time() if now is None else now
        with self.lock:
            status = self._status(now)
            detection = status['detection']
            return (observation is not None and detection['status'] == 'UNVERIFIED' and
                    observation == (self._instance, self.generation, self.observation_revision, detection['asset'], detection['market_type']))

    def status(self, now=None):
        with self.lock:
            return self._status(time.time() if now is None else now)

    def _status(self, now, tracker_evidence=None, timeframe_claim=None, rescan_frame=None, live_research=None):
        event = self.event
        if event and not -5 <= now - event['timestamp'] <= TTL:
            self.event_invalid = True
        fresh = bool(event and not self.event_invalid)
        # Called under State.lock: evaluate only ledger-issued client claims against current revision.
        # No client can choose evidence provenance, trust level or policy through this endpoint.
        lease = self.screen_lease
        if lease and (not fresh or lease['revision'] != self.observation_revision or
                      not lease['issued_at'] <= now <= lease['expires_at'] or
                      (lease['frame'] and now < lease['frame']['acquired_at'])):
            self._record_screen(lease, 'UNAVAILABLE', 'LEASE_STALE_OR_REVOKED', now)
            self.screen_lease = None
            self.screen_unavailable_reason = 'LEASE_STALE_OR_REVOKED'
            lease = None
        if lease and lease['frame'] and now > lease['frame']['expires_at']:
            self._record_screen(lease, 'UNAVAILABLE', 'FRAME_STALE', now)
            lease['frame'] = None  # Expired data cannot reappear after a clock change.
            self.screen_unavailable_reason = 'FRAME_STALE'
            lease['tracker'].reset_geometry()
        screen = lease['frame'] if lease and lease['frame'] and 0 <= now - lease['frame']['observed_at'] <= 6 else None
        gate_report = self.evidence_ledger.evaluate(now=now, generation=self.generation, revision=self.observation_revision,
                                                    screen_claim=screen, tracker_evidence=tracker_evidence if screen else None,
                                                    timeframe_claim=timeframe_claim if screen else None,
                                                    rescan_frame=rescan_frame if screen else None)
        if gate_report['provenance_status'] == 'EVIDENCE_STALE_OR_CLOCK_CHANGED':
            self.event_invalid = True
            fresh = False
            # Do not leave screen evidence attached to a revoked header revision.
            if self.screen_lease is not None:
                self._record_screen(self.screen_lease, 'UNAVAILABLE', 'LEASE_STALE_OR_REVOKED', now)
                self.screen_lease = None
                self.screen_unavailable_reason = 'LEASE_STALE_OR_REVOKED'
                screen = None
                gate_report = self.evidence_ledger.evaluate(now=now, generation=self.generation, revision=self.observation_revision)
        asset = event['asset'] if fresh else ''
        kind = event['market_type'] if fresh else 'UNKNOWN'
        reason = ('OTC SIGNALS DISABLED — MARKET UNVERIFIED' if kind == 'OTC' else
                  'NO VERIFIED BROKER PRICE OR LIVE FEED' if asset else 'MARKET UNKNOWN OR STALE')
        lifecycle = self.decisions.update(now=now, generation=self.generation, revision=self.observation_revision,
                                          asset=asset, market_type=kind, claimed_at=event['timestamp'] if event else now,
                                          provenance_status=gate_report['provenance_status'])
        return {'state': 'WAIT', 'signal': 'WAIT', 'reason': reason, 'account_context':'UNKNOWN',
                # This is an explicit blocker, not a K3 evaluator or a reusable pass.
                'k3': {'status':'BLOCKED', 'decision':'WAIT', 'performed':False,
                       'reasons':['NO_TRUSTED_FRESH_SOURCE', 'NO_VERIFIED_CLOSED_CANDLE',
                                  'NO_CANDIDATE_BOUND_FINAL_ACQUISITION']},
                'account_verification':'UNAVAILABLE', 'gate_evaluation': gate_report,
                'live_admission': eligible_live_analysis(None),
                'live_source': self.live_k3.source_status(),
                'k3_capability':'IMPLEMENTED_DENY_ALL_NO_AUTHENTICATED_CANDIDATE',
                'decision_lifecycle': lifecycle,
                'decision_history_status': 'DISABLED' if self.decisions.history is None else ('ERROR' if self.decisions.history_error else 'ENABLED'),
                'screen_history_status': 'DISABLED' if self.screen_history is None else ('ERROR' if self.screen_history_error else 'ENABLED'),
                'generation': self.generation, 'observation_revision': self.observation_revision, 'observation_instance': self._instance,
                'screen_diagnostic': ({**screen, 'classification':'CLIENT_CLAIM', 'decision':'WAIT', 'timeframe':'UNKNOWN',
                                       'candle_closure':'UNKNOWN',
                                       'single_frame_research':live_research if live_research is not None else {'status':'UNKNOWN', 'decision':'BLOCK'},
                                       'candle_tracking':{'status':('UNANCHORED' if tracker_evidence is not None else
                                                                   'UNKNOWN' if screen['geometry_status'] == 'PARTIAL' else 'INVALID'),
                                                          'identity':'UNKNOWN', 'timeframe':'UNKNOWN', 'scale':'UNKNOWN',
                                                          'closure':'UNKNOWN', 'decision':'WAIT'}} if screen else {'status':'UNAVAILABLE', 'decision':'WAIT',
                                                                                                         'reason':self.screen_unavailable_reason}),
                'detection': {'asset': asset, 'market_type': kind,
                              'observed_at': dt.datetime.fromtimestamp(event['timestamp'], dt.timezone.utc).isoformat() if fresh and asset else None,
                              'status': 'UNVERIFIED' if asset else ('STALE' if event and not fresh else 'UNKNOWN')},
                'scanner': {'status': event['scan_status'] if fresh else ('STALE' if event else 'UNAVAILABLE'),
                            'source': 'ACCESSIBILITY' if fresh else '', 'verification': 'UNVERIFIED'},
                'data_status': {'connected': False, 'fresh': False, 'source': '', 'status': 'UNAVAILABLE'},
                'history_status': 'DISABLED' if self.history is None else ('ERROR' if self.history_error else 'ENABLED'),
                'price': {'value': None, 'status': 'UNAVAILABLE'}}


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, address, token, state=None, outcome_history=None, early_history=None, mtf_history=None, pattern_history=None, zone_history=None, dataset_history=None, live_store=None):
        if address[0] != '127.0.0.1':
            raise ValueError('loopback only')
        super().__init__(address, Handler)
        self.token = token
        self.client_slots = threading.BoundedSemaphore(MAX_CLIENTS)
        self.state = state or State()
        self.outcome_history = outcome_history
        self.early_history = early_history
        self.mtf_history = mtf_history
        self.pattern_history = pattern_history
        self.zone_history = zone_history
        self.dataset_history = dataset_history
        self.live_store = live_store
        self.session_lock = threading.Lock()
        self.sessions = {}
        self.login_attempts = []

    def live_store_status(self):
        if self.live_store is None:
            return {'state':'DISABLED','decision':'WAIT','reason':'LIVE_STORE_NOT_PREPARED'}
        try:
            return self.live_store.status()
        except (sqlite3.Error, OSError, ValueError):
            return {'state':'BLOCKED','decision':'WAIT','reason':'LIVE_STORE_UNAVAILABLE_OR_CORRUPT'}

    def process_request(self, request, client_address):
        # A finite worker budget prevents idle local connections from creating
        # unbounded threads; handler socket timeouts still bound occupied slots.
        if not self.client_slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.client_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.client_slots.release()

    def handle_error(self, request, client_address):
        # Invalid/aborted TLS handshakes are untrusted local input, not an app crash.
        if isinstance(sys.exc_info()[1], ssl.SSLError):
            return
        super().handle_error(request, client_address)

    def issue_session(self):
        now = time.monotonic()
        with self.session_lock:
            self.sessions = {key: expiry for key, expiry in self.sessions.items() if expiry > now}
            if len(self.sessions) >= 16:
                return None
            session = secrets.token_urlsafe(32)
            self.sessions[session] = now + SESSION_TTL
            return session

    def session_valid(self, session):
        if not re.fullmatch(r'[A-Za-z0-9_-]{43}', session):
            return False
        with self.session_lock:
            return self.sessions.get(session, 0) > time.monotonic()

    def allow_login_attempt(self):
        now = time.monotonic()
        with self.session_lock:
            self.login_attempts = [t for t in self.login_attempts if now - t < 60]
            if len(self.login_attempts) >= 8:
                return False
            self.login_attempts.append(now)
            return True


class Handler(BaseHTTPRequestHandler):
    server_version = 'STG-Local/1'
    sys_version = ''
    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def log_message(self, *_args):
        pass  # Never log tokens, raw observations or URLs.

    def send_bytes(self, status, body, content_type, headers=()):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.send_header('Content-Length', str(len(body)))
        for key, value in headers:
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def reply(self, status, data):
        self.send_bytes(status, json.dumps(data, ensure_ascii=True, separators=(',', ':')).encode(), 'application/json')

    def valid_host(self):
        values = self.headers.get_all('Host', [])
        return len(values) == 1 and values[0].lower() == f'127.0.0.1:{self.server.server_port}'

    def valid_origin(self):
        values = self.headers.get_all('Origin', [])
        return len(values) == 1 and values[0] == f'https://127.0.0.1:{self.server.server_port}'

    def current_session(self):
        try:
            cookies = self.headers.get_all('Cookie', [])
            if len(cookies) > 1:
                return ''
            cookie = SimpleCookie(cookies[0] if cookies else '')
            return cookie['stg_session'].value if 'stg_session' in cookie else ''
        except CookieError:
            return ''

    def static_file(self, name, content_type):
        try:
            body = (FRONTEND / name).read_bytes()
        except OSError:
            self.reply(404, {'error': 'frontend unavailable'}); return
        self.send_bytes(200, body, content_type)

    def redirect(self, headers=()):
        self.send_bytes(303, b'', 'text/plain; charset=utf-8', [('Location', '/'), *headers])

    def authorized(self):
        if self.headers.get('Origin') is not None:
            self.reply(403, {'error': 'browser origin not allowed'})
            return False
        tokens = self.headers.get_all('X-Local-Token', [])
        if len(tokens) != 1 or not hmac.compare_digest(tokens[0].encode('utf-8'), self.server.token):
            self.reply(401, {'error': 'unauthorized'})
            return False
        return True

    def bounded_body(self, maximum):
        lengths = self.headers.get_all('Content-Length', [])
        if (len(lengths) != 1 or not re.fullmatch(r'[0-9]{1,6}', lengths[0]) or
                self.headers.get_all('Transfer-Encoding', [])):
            raise ValueError('invalid body framing')
        length = int(lengths[0])
        if not 0 < length <= maximum:
            raise ValueError('invalid body size')
        data = self.rfile.read(length)
        if len(data) != length:
            raise ValueError('incomplete body')
        return data

    def do_GET(self):
        if not self.valid_host():
            self.reply(403, {'error': 'invalid host'}); return
        path = urlsplit(self.path).path
        if path == '/':
            name = 'dashboard.html' if self.server.session_valid(self.current_session()) else 'login.html'
            self.static_file(name, 'text/html; charset=utf-8'); return
        if path in ('/dashboard.css', '/dashboard.js', '/history.js', '/candle-replay.js', '/risk-preview.js', '/research-datasets.js'):
            self.static_file(path[1:], 'text/css; charset=utf-8' if path.endswith('.css') else 'text/javascript; charset=utf-8'); return
        if path in ('/api/dashboard/status', '/api/dashboard/history', '/api/dashboard/screen-history', '/api/dashboard/wait-history', '/api/dashboard/outcomes', '/api/dashboard/early-history', '/api/dashboard/mtf-history', '/api/dashboard/pattern-history', '/api/dashboard/zone-history', '/api/dashboard/candle-datasets'):
            if self.headers.get('Origin') is not None and not self.valid_origin():
                self.reply(403, {'error': 'invalid origin'}); return
            if not self.server.session_valid(self.current_session()):
                self.reply(401, {'error': 'session required'}); return
            if path.endswith('/candle-datasets'):
                self.candle_datasets_response(); return
            if path.endswith('/zone-history'):
                self.zone_history_response(); return
            if path.endswith('/pattern-history'):
                self.pattern_history_response(); return
            if path.endswith('/mtf-history'):
                self.mtf_history_response(); return
            if path.endswith('/early-history'):
                self.early_history_response(); return
            if path.endswith('/outcomes'):
                self.outcome_history_response(); return
            if path.endswith('/wait-history'):
                self.wait_history_response(); return
            if path.endswith('/screen-history'):
                self.screen_history_response(); return
            if path.endswith('/history'):
                self.history_response(); return
            status = self.server.state.status()
            status['live_evidence_storage'] = self.server.live_store_status()
            self.reply(200, {'status': status}); return
        if not self.authorized(): return
        if path == '/api/zone-history':
            self.zone_history_response(); return
        if path == '/api/pattern-history':
            self.pattern_history_response(); return
        if path == '/api/mtf-history':
            self.mtf_history_response(); return
        if path == '/api/early-history':
            self.early_history_response(); return
        if path == '/api/outcomes':
            self.outcome_history_response(); return
        if path == '/api/history':
            self.history_response(); return
        if path == '/api/wait-history':
            self.wait_history_response(); return
        if path == '/api/screen-history':
            self.screen_history_response(); return
        if path != '/api/status':
            self.reply(404, {'error': 'not found'}); return
        self.reply(200, {'status': self.server.state.status()})

    def history_response(self):
        history = self.server.state.history
        if history is None:
            self.reply(200, {'enabled': False, 'observations': []}); return
        try:
            rows = history.recent()
        except (sqlite3.Error, OSError):
            self.reply(503, {'error': 'history unavailable'}); return
        self.reply(200, {'enabled': True, 'observations': rows})

    def screen_history_response(self):
        # No caller-supplied account scope: this database is UNKNOWN only.
        if urlsplit(self.path).query:
            self.reply(400, {'error':'screen history has no account filter'}); return
        history = self.server.state.screen_history
        try:
            rows = history.recent() if history is not None else []
        except (sqlite3.Error, OSError, ValueError):
            self.reply(503, {'error':'screen history unavailable'}); return
        self.reply(200, {'enabled':history is not None, 'account_context':'UNKNOWN', 'events':rows,
                         'recording_status':('DISABLED' if history is None else
                                              'ERROR' if self.server.state.screen_history_error else 'ENABLED')})

    def wait_history_response(self):
        history = self.server.state.decisions.history
        if history is None:
            self.reply(200, {'enabled': False, 'decisions': []}); return
        try:
            rows = history.recent()
        except (sqlite3.Error, OSError):
            self.reply(503, {'error': 'history unavailable'}); return
        self.reply(200, {'enabled': True, 'decisions': rows})

    def outcome_history_response(self):
        try:
            query = parse_qs(urlsplit(self.path).query, keep_blank_values=True, strict_parsing=True, max_num_fields=2)
            if set(query) - {'category', 'account_context'} or any(len(v) != 1 for v in query.values()):
                raise ValueError('invalid filter')
            category = query.get('category', [None])[0]
            # Validate filters even if history is disabled.
            allowed = {'VERIFIED_BROKER_OUTCOME', 'UNVERIFIED_OBSERVATION', 'HYPOTHETICAL_BACKTEST', 'UNKNOWN_OUTCOME'}
            if category is not None and category not in allowed:
                raise ValueError('invalid category')
            # Legacy clients without an explicit context may see only legacy
            # UNKNOWN records, never a mixture of Demo and Real accounts.
            account = query.get('account_context', ['UNKNOWN'])[0]
            if account not in ('DEMO', 'REAL', 'UNKNOWN'):
                raise ValueError('invalid account context')
        except ValueError:
            self.reply(400, {'error': 'invalid outcome filter'}); return
        history = self.server.outcome_history
        try:
            rows = history.recent(category=category, account_context=account) if history is not None else []
        except (sqlite3.Error, OSError, ValueError):
            self.reply(503, {'error': 'outcome history unavailable'}); return
        self.reply(200, {'enabled': history is not None, 'outcomes': rows})

    def early_history_response(self):
        try:
            query = parse_qs(urlsplit(self.path).query, keep_blank_values=True, strict_parsing=True, max_num_fields=1)
            if set(query) != {'account_context'} or len(query['account_context']) != 1 or query['account_context'][0] not in ('DEMO','REAL'):
                raise ValueError('explicit account required')
        except ValueError:
            self.reply(400, {'error':'invalid early history filter'}); return
        history = self.server.early_history
        try:
            rows = history.recent(query['account_context'][0]) if history is not None else []
        except (sqlite3.Error, OSError, ValueError):
            self.reply(503, {'error':'early history unavailable'}); return
        self.reply(200, {'enabled':history is not None, 'hypotheses':rows})

    def zone_history_response(self):
        try:
            query = parse_qs(urlsplit(self.path).query, keep_blank_values=True, strict_parsing=True, max_num_fields=1)
            if set(query) != {'account_context'} or len(query['account_context']) != 1 or query['account_context'][0] not in ('DEMO', 'REAL'):
                raise ValueError('explicit account required')
        except ValueError:
            self.reply(400, {'error':'invalid zone history filter'}); return
        history = self.server.zone_history
        try:
            rows = history.recent(query['account_context'][0]) if history is not None else []
        except (sqlite3.Error, OSError, ValueError, TypeError, UnicodeError):
            self.reply(503, {'error':'zone history unavailable'}); return
        self.reply(200, {'enabled':history is not None, 'zones':rows})

    def pattern_history_response(self):
        try:
            query = parse_qs(urlsplit(self.path).query, keep_blank_values=True, strict_parsing=True, max_num_fields=1)
            if set(query) != {'account_context'} or len(query['account_context']) != 1 or query['account_context'][0] not in ('DEMO', 'REAL'):
                raise ValueError('explicit account required')
        except ValueError:
            self.reply(400, {'error':'invalid pattern history filter'}); return
        history = self.server.pattern_history
        try:
            rows = history.recent(query['account_context'][0]) if history is not None else []
        except (sqlite3.Error, OSError, ValueError, TypeError, UnicodeError):
            self.reply(503, {'error':'pattern history unavailable'}); return
        self.reply(200, {'enabled':history is not None, 'patterns':rows})

    def mtf_history_response(self):
        try:
            query = parse_qs(urlsplit(self.path).query, keep_blank_values=True, strict_parsing=True, max_num_fields=1)
            if set(query) != {'account_context'} or len(query['account_context']) != 1 or query['account_context'][0] not in ('DEMO', 'REAL'):
                raise ValueError('explicit account required')
        except ValueError:
            self.reply(400, {'error':'invalid multi-timeframe history filter'}); return
        history = self.server.mtf_history
        try:
            rows = history.recent(query['account_context'][0]) if history is not None else []
            episodes = history.recent_episodes(query['account_context'][0]) if history is not None else []
        except (sqlite3.Error, OSError, ValueError, TypeError, UnicodeError):
            self.reply(503, {'error':'multi-timeframe history unavailable'}); return
        self.reply(200, {'enabled':history is not None, 'snapshots':rows, 'disagreements':episodes})

    def candle_datasets_response(self):
        try:
            query = parse_qs(urlsplit(self.path).query, keep_blank_values=True, strict_parsing=True, max_num_fields=1)
            if set(query) != {'account_context'} or len(query['account_context']) != 1 or query['account_context'][0] not in ('DEMO','REAL','UNKNOWN'):
                raise ValueError('explicit scope required')
        except ValueError:
            self.reply(400, {'error':'invalid dataset scope'}); return
        history = self.server.dataset_history
        try:
            rows = history.recent(query['account_context'][0]) if history is not None else []
        except (sqlite3.Error, OSError, TypeError, ValueError):
            self.reply(503, {'error':'dataset history unavailable or corrupt'}); return
        self.reply(200, {'enabled':history is not None, 'datasets':rows})

    def dataset_replay(self):
        if not self.valid_origin() or not self.server.session_valid(self.current_session()):
            self.reply(403, {'error':'session and same origin required'}); return
        if self.server.dataset_history is None:
            self.reply(503, {'error':'dataset history disabled'}); return
        try:
            if len(self.headers.get_all('Content-Type', [])) != 1 or self.headers.get_content_type() != 'application/json': raise ValueError('invalid request')
            request = json.loads(self.bounded_body(2048).decode('utf-8'), object_pairs_hook=unique_json_object)
            if not isinstance(request,dict) or not {'id','account_context'} <= set(request) <= {'id','account_context','context_id','horizon_seconds'}:
                raise ValueError('invalid fields')
            report = self.server.dataset_history.replay(request['id'],request['account_context'],request.get('context_id'),request.get('horizon_seconds',300))
        except (ValueError, TypeError, UnicodeError, OverflowError, RecursionError, sqlite3.Error, OSError):
            self.reply(400, {'error':'dataset unavailable, corrupt or scope mismatch'}); return
        self.reply(200, {'research':report})

    def dataset_compare(self):
        if not self.valid_origin() or not self.server.session_valid(self.current_session()):
            self.reply(403, {'error':'session and same origin required'}); return
        if self.server.dataset_history is None:
            self.reply(503, {'error':'dataset history disabled'}); return
        try:
            if len(self.headers.get_all('Content-Type', [])) != 1 or self.headers.get_content_type() != 'application/json': raise ValueError('invalid request')
            request = json.loads(self.bounded_body(2048).decode('utf-8'), object_pairs_hook=unique_json_object)
            if not isinstance(request,dict) or set(request) != {'left','right','account_context'}: raise ValueError('invalid fields')
            if __package__:
                from .research_batch import compare_batches
            else:
                from research_batch import compare_batches
            left = self.server.dataset_history.get(request['left'],request['account_context'])
            right = self.server.dataset_history.get(request['right'],request['account_context'])
            result = compare_batches(left,right)
        except (ValueError, TypeError, UnicodeError, OverflowError, RecursionError, sqlite3.Error, OSError):
            self.reply(400, {'error':'datasets unavailable, corrupt or scope mismatch'}); return
        self.reply(200, {'comparison':result})

    def external_research(self):
        """User-initiated research only; no caller-supplied key or endpoint."""
        if not self.valid_origin() or not self.server.session_valid(self.current_session()):
            self.reply(403, {'error':'session and same origin required'}); return
        try:
            if len(self.headers.get_all('Content-Type', [])) != 1 or self.headers.get_content_type() != 'application/json': raise ValueError('invalid request')
            request = json.loads(self.bounded_body(2048).decode('utf-8'), object_pairs_hook=unique_json_object)
            if not isinstance(request,dict) or set(request) != {'asset','period_seconds'}: raise ValueError('invalid fields')
            if __package__:
                from .candle_adapters import TwelveDataAdapter, MarketScope, EvidenceState
                from .research_batch import replay_batch
            else:
                from candle_adapters import TwelveDataAdapter, MarketScope, EvidenceState
                from research_batch import replay_batch
            scope = MarketScope(request['asset'],'NORMAL',request['period_seconds'],'UNKNOWN')
            batch = TwelveDataAdapter().fetch(scope, now=dt.datetime.now(dt.timezone.utc))
            if batch.state != EvidenceState.VALIDATED:
                self.reply(200, {'preview':batch.preview(),'research':None}); return
            report = replay_batch(batch)
            report['dataset_history_status'] = 'DISABLED'
            if self.server.dataset_history is not None:
                try:
                    report['dataset_ids'] = self.server.dataset_history.record_many([batch])
                    report['dataset_history_status'] = 'RECORDED_OR_EXISTING'
                except (sqlite3.Error, OSError, ValueError, TypeError):
                    report['dataset_history_status'] = 'ERROR'
        except (ValueError, TypeError, UnicodeError, OverflowError, RecursionError):
            self.reply(400, {'error':'invalid external research request'}); return
        self.reply(200, {'preview':batch.preview(), 'research':report})

    def import_preview(self):
        """Strict, response-only import preview; never saves or touches live state."""
        if not self.valid_origin() or not self.server.session_valid(self.current_session()):
            self.reply(403, {'error':'session and same origin required'}); return
        try:
            if len(self.headers.get_all('Content-Type', [])) != 1 or self.headers.get_content_type() != 'application/json':
                raise ValueError('invalid request')
            request = json.loads(self.bounded_body(140000).decode('utf-8'), object_pairs_hook=unique_json_object)
            if not isinstance(request, dict) or set(request) != {'csv_base64','asset','market_type','period_seconds','account_context'} or not isinstance(request['csv_base64'], str):
                raise ValueError('invalid request')
            import base64, binascii
            try:
                raw = base64.b64decode(request['csv_base64'], validate=True)
            except (ValueError, binascii.Error):
                raise ValueError('invalid base64')
            if __package__:
                from .candle_adapters import LocalCsvAdapter, MarketScope
            else:
                from candle_adapters import LocalCsvAdapter, MarketScope
            scope = MarketScope(request['asset'], request['market_type'], request['period_seconds'], request['account_context'])
            batch = LocalCsvAdapter(raw).fetch(scope, now=dt.datetime.now(dt.timezone.utc))
        except (ValueError, TypeError, UnicodeError, OverflowError, csv.Error, RecursionError):
            self.reply(400, {'error':'Invalid import preview request.'}); return
        self.reply(200, {'preview':batch.preview()})

    def candle_replay(self, dual_market=False, strict_import=False):
        # Imported offline data never modifies live state, history or signals.
        if not self.valid_origin() or not self.server.session_valid(self.current_session()):
            self.reply(403, {'error': 'session and same origin required'}); return
        try:
            if len(self.headers.get_all('Content-Type', [])) != 1 or self.headers.get_content_type() != 'application/json':
                raise ValueError('invalid request')
            request = json.loads(self.bounded_body(230000 if dual_market else 128000).decode('utf-8'), object_pairs_hook=unique_json_object)
            required = {'csv', 'asset', 'market_type', 'period_seconds', 'account_context'}
            if (not isinstance(request, dict) or not required <= set(request) <= required | ({'horizon_seconds', 'context_csv', 'context_period_seconds'} if dual_market else set()) or
                    request['account_context'] not in ('DEMO', 'REAL') or request['market_type'] != 'NORMAL'):
                raise ValueError('invalid account context or unsupported market')
            strict_previews = None
            if strict_import:
                if __package__:
                    from .candle_adapters import LocalCsvAdapter, MarketScope, EvidenceState
                else:
                    from candle_adapters import LocalCsvAdapter, MarketScope, EvidenceState
                if (not isinstance(request['csv'], str) or ('context_csv' in request and not isinstance(request['context_csv'], str)) or
                        (('context_csv' in request) != ('context_period_seconds' in request))):
                    raise ValueError('CSV text and context timeframe required')
                scope = MarketScope(request['asset'], request['market_type'], request['period_seconds'], request['account_context'])
                imported_at = dt.datetime.now(dt.timezone.utc)
                batches = [LocalCsvAdapter(request['csv'].encode('utf-8')).fetch(scope, now=imported_at)]
                if 'context_csv' in request:
                    context_scope = MarketScope(request['asset'], request['market_type'], request.get('context_period_seconds'), request['account_context'])
                    batches.append(LocalCsvAdapter(request['context_csv'].encode('utf-8')).fetch(context_scope, now=imported_at))
                if any(batch.state != EvidenceState.VALIDATED for batch in batches):
                    self.reply(422, {'error':'Strict import rejected.', 'previews':[batch.preview() for batch in batches]}); return
                strict_previews = [batch.preview() for batch in batches]
                # Existing replay expects a bare header; preserve original-byte hash above.
                request['csv'] = request['csv'].removeprefix('\ufeff')
                if 'context_csv' in request:
                    request['context_csv'] = request['context_csv'].removeprefix('\ufeff')
            if dual_market:
                if strict_import:
                    if __package__:
                        from .research_batch import replay_batch
                    else:
                        from research_batch import replay_batch
                    result = replay_batch(batches[0], context=batches[1] if len(batches) > 1 else None,
                                          horizon_seconds=request.get('horizon_seconds', 300))
                else:
                    if __package__:
                        from .dual_market_research import analyze_research_csv
                    else:
                        from dual_market_research import analyze_research_csv
                    result = analyze_research_csv(request['csv'], request['asset'], request['market_type'], request['period_seconds'],
                                                  account_context=request['account_context'], horizon_seconds=request.get('horizon_seconds', 300),
                                                  context_csv=request.get('context_csv'), context_period_seconds=request.get('context_period_seconds'))
            else:
                if __package__:
                    from .candle_intelligence import analyze_csv
                else:
                    from candle_intelligence import analyze_csv
                result = analyze_csv(request['csv'], request['asset'], request['market_type'], request['period_seconds'], account_context=request['account_context'])
        except (ValueError, TypeError, UnicodeError, OverflowError, csv.Error, RecursionError):
            message = 'Invalid import, unsupported market, or limits exceeded.' if dual_market else 'Invalid import, unsupported market, or limits exceeded. OTC is blocked.'
            self.reply(400, {'error': message}); return
        # User-selected account is a claim, not broker-verified identity.
        result['account_context'] = request['account_context']
        result['account_verification'] = 'USER_CLAIM_UNVERIFIED'
        if strict_previews is not None:
            result['strict_import_previews'] = strict_previews
            result['dataset_history_status'] = 'DISABLED'
            if self.server.dataset_history is not None:
                try:
                    result['dataset_ids'] = self.server.dataset_history.record_many(batches)
                    result['dataset_history_status'] = 'RECORDED_OR_EXISTING'
                except (sqlite3.Error, OSError, ValueError, TypeError):
                    result['dataset_history_status'] = 'ERROR'
        if dual_market:
            zone_history = self.server.zone_history
            result['zone_history_status'] = 'DISABLED'
            if zone_history is not None:
                try:
                    counts = zone_history.record_research(result, time.time())
                    result['zone_history_status'] = ('RECORDED' if counts['inserted'] or counts['events_added'] else
                                                     'ALREADY_RECORDED' if counts['existing'] else 'NO_ZONES')
                    result['zone_history_counts'] = counts
                except (sqlite3.Error, OSError, ValueError, TypeError):
                    result['zone_history_status'] = 'ERROR'
            pattern_history = self.server.pattern_history
            result['pattern_history_status'] = 'DISABLED'
            if pattern_history is not None:
                try:
                    counts = pattern_history.record_research(result, time.time())
                    result['pattern_history_status'] = ('RECORDED' if counts['inserted'] or counts['events_added'] else
                                                        'ALREADY_RECORDED' if counts['existing'] else 'NO_PATTERNS')
                    result['pattern_history_counts'] = counts
                except (sqlite3.Error, OSError, ValueError, TypeError):
                    result['pattern_history_status'] = 'ERROR'
            mtf_history = self.server.mtf_history
            result['mtf_history_status'] = 'DISABLED'
            if mtf_history is not None:
                try:
                    counts = mtf_history.record_research(result, time.time())
                    result['mtf_history_status'] = ('RECORDED' if counts['inserted'] or counts['episodes_inserted'] or counts['events_added'] else
                                                    'ALREADY_RECORDED' if counts['existing'] else 'NO_SNAPSHOTS')
                    result['mtf_history_counts'] = counts
                except (sqlite3.Error, OSError, ValueError, TypeError):
                    result['mtf_history_status'] = 'ERROR'
            early_history = self.server.early_history
            result['early_history_status'] = 'DISABLED'
            if early_history is not None:
                try:
                    counts = early_history.record_research(result, time.time())
                    result['early_history_status'] = ('RECORDED_HYPOTHESES' if counts['inserted'] else
                                                      'ALREADY_RECORDED' if counts['existing'] else 'NO_HYPOTHESES')
                    result['early_history_counts'] = counts
                except (sqlite3.Error, OSError, ValueError, TypeError):
                    result['early_history_status'] = 'ERROR'
            history = self.server.outcome_history
            result['outcome_history_status'] = 'DISABLED'
            if history is not None:
                try:
                    counts = history.record_research(result, time.time())
                    result['outcome_history_status'] = ('RECORDED_HYPOTHETICAL_ONLY' if counts['inserted'] else
                                                        'ALREADY_RECORDED_HYPOTHETICAL_ONLY' if counts['existing'] else
                                                        'NO_HYPOTHETICAL_FOLDS')
                    result['outcome_history_counts'] = counts
                except (sqlite3.Error, OSError, ValueError):
                    result['outcome_history_status'] = 'ERROR'
        self.reply(200, {'research': result})

    def risk_preview(self):
        if not self.valid_origin() or not self.server.session_valid(self.current_session()):
            self.reply(403, {'error':'session and same origin required'}); return
        try:
            if len(self.headers.get_all('Content-Type', [])) != 1 or self.headers.get_content_type() != 'application/json':
                raise ValueError('invalid request')
            request = json.loads(self.bounded_body(40000).decode('utf-8'), object_pairs_hook=unique_json_object)
            keys = {'account_context','market_type','asset','calendar_csv','before_minutes','after_minutes',
                    'balance','risk_percent','max_risk_percent','loss_per_unit','daily_loss','daily_loss_limit',
                    'consecutive_losses','loss_limit','cooldown_remaining_minutes'}
            if not isinstance(request, dict) or set(request) != keys:
                raise ValueError('invalid fields')
            if __package__:
                from .risk_controls import preview
            else:
                from risk_controls import preview
            result = preview(**request, now=dt.datetime.now(dt.timezone.utc).isoformat())
        except (ValueError, TypeError, UnicodeError, OverflowError, csv.Error, RecursionError):
            self.reply(400, {'error':'Invalid risk preview or manual calendar.'}); return
        self.reply(200, {'risk_preview':result})

    def do_POST(self):
        if not self.valid_host():
            self.reply(403, {'error': 'invalid host'}); return
        path = urlsplit(self.path).path
        if path == '/api/dashboard/risk-preview':
            self.risk_preview(); return
        if path == '/api/dashboard/import-preview':
            self.import_preview(); return
        if path == '/api/dashboard/candle-dataset-replay':
            self.dataset_replay(); return
        if path == '/api/dashboard/candle-dataset-compare':
            self.dataset_compare(); return
        if path == '/api/dashboard/external-research':
            self.external_research(); return
        if path == '/api/dashboard/candle-replay':
            self.candle_replay(); return
        if path == '/api/dashboard/strict-market-research':
            self.candle_replay(dual_market=True, strict_import=True); return
        if path == '/api/dashboard/market-research':
            self.candle_replay(dual_market=True); return
        if path in ('/dashboard/login', '/dashboard/logout'):
            if not self.valid_origin():
                self.reply(403, {'error': 'invalid origin'}); return
            if path == '/dashboard/logout':
                session = self.current_session()
                with self.server.session_lock:
                    self.server.sessions.pop(session, None)
                self.redirect([('Set-Cookie', 'stg_session=; Max-Age=0; Secure; HttpOnly; SameSite=Strict; Path=/')]); return
            if not self.server.allow_login_attempt():
                self.reply(429, {'error': 'too many attempts'}); return
            try:
                if len(self.headers.get_all('Content-Type', [])) != 1 or self.headers.get_content_type() != 'application/x-www-form-urlencoded':
                    raise ValueError('invalid form')
                fields = parse_qs(self.bounded_body(512).decode('utf-8'), strict_parsing=True, max_num_fields=1)
                values = fields.get('token', [])
                if set(fields) != {'token'} or len(values) != 1:
                    raise ValueError('invalid form')
                supplied = values[0].encode('utf-8')
            except (ValueError, UnicodeError):
                self.reply(400, {'error': 'invalid form'}); return
            if not hmac.compare_digest(supplied, self.server.token):
                self.reply(401, {'error': 'invalid token'}); return
            session = self.server.issue_session()
            if not session:
                self.reply(503, {'error': 'too many sessions'}); return
            self.redirect([('Set-Cookie', f'stg_session={session}; Max-Age={SESSION_TTL}; Secure; HttpOnly; SameSite=Strict; Path=/')]); return
        if not self.authorized(): return
        if path not in ('/api/detection/event', '/api/screen/start', '/api/screen/frame', '/api/screen/stop',
                        '/api/screen/rescan/start', '/api/screen/rescan/finish'):
            self.reply(404, {'error': 'not found'}); return
        try:
            request = json.loads(self.bounded_body(MAX_BODY).decode('utf-8'), object_pairs_hook=unique_json_object)
            if path == '/api/screen/start':
                self.reply(200, self.server.state.start_screen(request)); return
            if path == '/api/screen/stop':
                self.reply(200, self.server.state.stop_screen(request)); return
            if path == '/api/screen/rescan/start':
                self.reply(200, self.server.state.start_screen_rescan(request)); return
            if path == '/api/screen/rescan/finish':
                self.reply(200, self.server.state.finish_screen_rescan(request)); return
            status = (self.server.state.screen_frame(request) if path == '/api/screen/frame'
                      else self.server.state.update(request))
        except (ValueError, UnicodeError, json.JSONDecodeError, RecursionError, TypeError):
            self.reply(400, {'error': 'invalid observation'}); return
        self.reply(200, {'status': status})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--config-dir', type=Path, default=Path.home() / '.stg-phone')
    parser.add_argument('--record-detections', action='store_true', help='opt in to private unverified detection history')
    parser.add_argument('--record-wait-decisions', action='store_true', help='opt in to separate private WAIT-decision transition history (no prices or outcomes)')
    parser.add_argument('--record-screen-diagnostics', action='store_true', help='opt in to private UNKNOWN-account screen diagnostic transitions (no prices, pixels or candidate IDs)')
    parser.add_argument('--record-research-outcomes', action='store_true', help='opt in to private hypothetical research summaries (CSV SHA-256 and aggregate counts; never broker outcomes)')
    parser.add_argument('--record-early-research', action='store_true', help='opt in to private offline hypotheses (includes claimed reference price; not live signals)')
    parser.add_argument('--record-mtf-research', action='store_true', help='opt in to private offline multi-timeframe snapshots (includes claimed OHLC; not signals)')
    parser.add_argument('--record-pattern-research', action='store_true', help='opt in to private offline pattern lifecycle history (includes claimed OHLC; not signals)')
    parser.add_argument('--record-zone-research', action='store_true', help='opt in to private offline pivot-zone/proxy history (includes claimed OHLC; not signals)')
    parser.add_argument('--record-candle-datasets', action='store_true', help='opt in to unencrypted private research candles for deterministic replay; never live history')
    parser.add_argument('--prepare-live-evidence-store', action='store_true', help='opt in to separate empty-only live schema; no source is approved and writes remain disabled')
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('port must be 1024..65535')
    token = (args.config_dir / 'token').read_bytes().strip()
    if len(token) < 32 or len(token) > 256 or any(c < 33 or c > 126 for c in token):
        raise SystemExit('Invalid local token. Run backend/setup_phone.sh first.')
    history = None
    if args.record_detections:
        try:
            if __package__:
                from .detection_history import DetectionHistory
            else:
                from detection_history import DetectionHistory
            history = DetectionHistory(args.config_dir / 'detection-history.sqlite3')
        except (ValueError, OSError, sqlite3.Error) as exc:
            raise SystemExit('Cannot initialize private detection history; check directory permissions and database.') from exc
    decision_history = None
    if args.record_wait_decisions:
        try:
            if __package__:
                from .detection_history import WaitDecisionHistory
            else:
                from detection_history import WaitDecisionHistory
            decision_history = WaitDecisionHistory(args.config_dir / 'wait-decisions.sqlite3')
        except (ValueError, OSError, sqlite3.Error) as exc:
            raise SystemExit('Cannot initialize private WAIT-decision history; check permissions and database.') from exc
    screen_history = None
    if args.record_screen_diagnostics:
        try:
            if __package__:
                from .detection_history import ScreenDiagnosticHistory
            else:
                from detection_history import ScreenDiagnosticHistory
            screen_history = ScreenDiagnosticHistory(args.config_dir / 'screen-diagnostics.sqlite3')
        except (ValueError, OSError, sqlite3.Error) as exc:
            raise SystemExit('Cannot initialize private screen diagnostic history; check permissions and database.') from exc
    outcome_history = None
    if args.record_research_outcomes:
        try:
            if __package__:
                from .detection_history import ResearchOutcomeHistory
            else:
                from detection_history import ResearchOutcomeHistory
            outcome_history = ResearchOutcomeHistory(args.config_dir / 'research-outcomes.sqlite3')
        except (ValueError, OSError, sqlite3.Error) as exc:
            raise SystemExit('Cannot initialize private research outcome history; check permissions and database.') from exc
    early_history = None
    if args.record_early_research:
        try:
            if __package__:
                from .detection_history import EarlyResearchHistory
            else:
                from detection_history import EarlyResearchHistory
            early_history = EarlyResearchHistory(args.config_dir / 'early-research.sqlite3')
        except (ValueError, OSError, sqlite3.Error) as exc:
            raise SystemExit('Cannot initialize private early research history; check permissions and database.') from exc
    mtf_history = None
    if args.record_mtf_research:
        try:
            if __package__:
                from .multi_timeframe_history import MultiTimeframeHistory
            else:
                from multi_timeframe_history import MultiTimeframeHistory
            mtf_history = MultiTimeframeHistory(args.config_dir / 'multi-timeframe.sqlite3')
        except (ValueError, OSError, sqlite3.Error) as exc:
            raise SystemExit('Cannot initialize private multi-timeframe history; check permissions and database.') from exc
    pattern_history = None
    if args.record_pattern_research:
        try:
            if __package__:
                from .pattern_history import PatternHistory
            else:
                from pattern_history import PatternHistory
            pattern_history = PatternHistory(args.config_dir / 'pattern-research.sqlite3')
        except (ValueError, OSError, sqlite3.Error) as exc:
            raise SystemExit('Cannot initialize private pattern history; check permissions and database.') from exc
    zone_history = None
    if args.record_zone_research:
        try:
            if __package__:
                from .zone_history import ZoneHistory
            else:
                from zone_history import ZoneHistory
            zone_history = ZoneHistory(args.config_dir / 'zone-research.sqlite3')
        except (ValueError, OSError, sqlite3.Error) as exc:
            raise SystemExit('Cannot initialize private zone history; check permissions and database.') from exc
    dataset_history = None
    if args.record_candle_datasets:
        try:
            if __package__:
                from .research_datasets import ResearchDatasetHistory
            else:
                from research_datasets import ResearchDatasetHistory
            dataset_history = ResearchDatasetHistory(args.config_dir / 'candle-datasets.sqlite3')
        except (ValueError, OSError, sqlite3.Error) as exc:
            raise SystemExit('Cannot initialize private research datasets; check permissions and database.') from exc
    live_store = None
    if args.prepare_live_evidence_store:
        try:
            if __package__:
                from .live_evidence_store import VerifiedLiveStore
            else:
                from live_evidence_store import VerifiedLiveStore
            live_store = VerifiedLiveStore(args.config_dir / 'live-evidence.sqlite3')
        except (ValueError, OSError, sqlite3.Error) as exc:
            raise SystemExit('Cannot initialize empty live evidence store; check permissions and integrity.') from exc
    server = LocalServer(('127.0.0.1', args.port), token, State(history, decision_history, screen_history), outcome_history, early_history, mtf_history, pattern_history, zone_history, dataset_history, live_store)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(str(args.config_dir / 'cert.pem'), str(args.config_dir / 'key.pem'))
    # Defer handshakes to bounded worker threads. An idle local client must
    # not block accept() before Handler.setup can apply the socket timeout.
    server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    print(f'STG local bridge on https://127.0.0.1:{args.port} — WAIT only', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
