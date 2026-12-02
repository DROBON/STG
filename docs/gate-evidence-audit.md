# 28-gate evidence audit

The existing gate inventory and rules are retained. This is an audit of the **live WAIT-only bridge**, not a claim that any producer is trusted. `LiveEvidenceLedger.evaluate` is the integration point. Header, OCR and screen entries are CLIENT_CLAIM/UNVERIFIED; they lack independent identity and cannot yield a verified positive gate. All other gates have no live evidence producer. Diagnostic FINAL_RESCAN is not K3. The bridge always returns WAIT, even if synthetic gate tests supply all PASS.

Synthetic `FINAL_RESCAN` and `FINAL_PRICE_CANDLE_REVALIDATION` checks also require the evidence envelope's candle reference to match the rechecked candle ID. This prevents a mismatched synthetic envelope from passing the rule; it does not make the diagnostic ticket a genuine K3 or authenticate the source.

For every gate, the envelope must have a finite UTC-seconds `observed_at` in `[now - max_evidence_age_seconds, now]` (policy >0, <=300 s); future, stale, missing, malformed or unsupported evidence is UNKNOWN. An explicit contradiction is FAIL; unverified positive evidence is UNKNOWN. Critical UNKNOWN, FAIL and NOT_APPLICABLE block. Frame/candle reference bindings are checked for the applicable rules. `time_fresh`-based rules also enforce the separate `max_age_seconds`; entry, expiry and final rescan apply their additional rule-specific timing. No live approved source or policy exists. See `backend/gate_evaluation.py` for precise validation and `backend/tests/test_gate_evaluation.py` for per-gate synthetic positive, negative, unverified, stale, malformed and missing cases; these fixtures do not demonstrate real evidence.

| Gate | Current live producer | Rule | Required condition |
|---|---|---|---|
| `TARGET_APP_CHART` | none | `target` | Foreground observed package matches expected package and chart is recognized |
| `PAIR_VERIFIED` | unverified accessibility header | `verified_pair` | Independently observed and expected pair agree |
| `TIMEFRAME_VERIFIED` | unverified opt-in OCR claim | `timeframe` | Independently observed and expected timeframe agree |
| `MARKET_CLASSIFICATION` | unverified accessibility header | `classification` | Independent header and source market classifications agree |
| `ENGINE_MATCH` | none | `engine_match` | Selected engine matches market classification |
| `SOURCE_QUALITY` | none | `source_quality` | Authorized broker-compatible source with integrity check |
| `DATA_FRESHNESS` | none | `time_fresh` | Source observation age is within approved maximum |
| `SCREEN_CURRENT` | unverified screen metadata | `screen_current` | Foreground frame exists and is within approved maximum age |
| `EXTRACTION_QUALITY` | unverified screen metadata | `extraction` | Verified extraction, not clipped or screen-estimated |
| `CANDLE_INTEGRITY` | unanchored screen estimate | `candle` | Positive valid OHLC and closed candle |
| `MISSING_DATA` | none | `continuity` | Aligned consecutive candle intervals without duplicates or gaps |
| `SOURCE_SCREEN_CONFLICT` | none | `price_conflict` | Source and screen prices agree within approved tolerance |
| `PATTERN_EVIDENCE` | none | `pattern` | At least one pattern exists |
| `PATTERN_CONFIRMATION` | none | `confirmation` | Same pattern is confirmed after its formation |
| `STRUCTURE` | none | `structure` | Minimum approved confirmed pivots and aligned structure direction |
| `REGIME` | none | `regime` | Observed regime is within approved policy |
| `SUPPORT_RESISTANCE_RISK` | none | `zone_risk` | Price outside opposing zone by approved distance |
| `REJECTION_BREAKOUT` | none | `rejection_breakout` | Confirmed event agrees with candidate direction |
| `DIRECTIONAL_CONFLICT` | none | `direction_conflict` | Nonempty supporting directions agree with candidate |
| `OPPOSING_ZONE_RISK` | none | `zone_risk` | Price outside opposing zone by approved distance |
| `ENTRY_TIMING` | none | `entry_timing` | Entry inside approved delay and before expiry |
| `SIGNAL_FRESHNESS` | none | `time_fresh` | Signal age within approved maximum |
| `FINAL_RESCAN` | diagnostic rescan frame (not K3) | `final_rescan` | New fresh frame matches revision, market, timeframe, candle and scale; OCR/candle rechecked |
| `FINAL_PRICE_CANDLE_REVALIDATION` | none | `final_candle` | Closed candle and scale match with all OHLC within approved tolerance |
| `INVALIDATION` | none | `invalidation` | Analysis identity is unchanged and not invalidated |
| `EXPIRY_TIMEFRAME` | none | `expiry` | Expiry equals approved number of timeframe bars |
| `OTC_CALIBRATION` | none | `otc_calibration` | OTC-specific sample minimum and model version match |
| `MODEL_ANALYSIS_REVISION` | none | `model_revision` | Model, analysis revision and analysis frame match current state |

The retained OTC calibration rule is legacy inventory only; even NOT_APPLICABLE is blocking. Real-only product boundaries must not be interpreted as removing this gate or authorizing OTC. Gate policies, trustworthy timestamp/source provenance and atomic candidate-bound final acquisition remain unresolved.
