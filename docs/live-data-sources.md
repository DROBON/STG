# Data sources and provider boundary

See [typed adapter and strict import boundary](trusted-candle-adapters.md) for the new import workflow, provider research and remaining live-evidence limitations. Neither adapter is approved for live decisions.

No provider is approved or verified for Quotex, normal or OTC. `backend/providers.py` defines an abstract research provider; the default raises `FeedUnavailable`. The Twelve Data research adapter supports only explicit normal FX, requires `TWELVE_DATA_API_KEY` locally, requests HTTPS without redirects, rejects invalid or stale/gapped candle sequences, and always marks broker compatibility false. It is not connected to the app or tested against Twelve Data: this environment cannot reach that host and no key is configured. The request URL includes the key, but it is never intentionally logged or sent to the frontend; protect environment/process access. Research terms, pricing, quota and restrictions directly before using a provider. Do not paste keys into chat.

Quotex's own site describes quotes in its platform, not an independently verified authorized developer feed. Independent third-party vendors claim access but are not vetted. Standard FX prices do not establish Quotex or OTC equivalence. No live provider or OTC data is fabricated. Details and sources: [research](repository-research.md), [readiness](live-readiness.md).
