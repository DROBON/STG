"""Read-only provider contract for research. No provider is approved for Quotex.

This is intentionally not connected to the WAIT-only bridge. Provider responses
or configuration may never self-certify broker compatibility.
"""
from abc import ABC, abstractmethod
if __package__:
    from .market_data import FeedUnavailable, fetch_twelve_data
else:
    from market_data import FeedUnavailable, fetch_twelve_data


class MarketDataProvider(ABC):
    """Fetch explicitly identified, closed candle data or raise FeedUnavailable."""
    @abstractmethod
    def fetch(self, pair: str, market_type: str, interval: str, now=None) -> dict:
        raise NotImplementedError


class TwelveDataResearchProvider(MarketDataProvider):
    """Unverified external normal-FX provider; never a Quotex-compatible source."""
    def fetch(self, pair: str, market_type: str, interval: str = '1min', now=None) -> dict:
        return fetch_twelve_data(pair, market_type, interval, now)


class UnavailableProvider(MarketDataProvider):
    """Fail-closed default when no authorized, verified source is configured."""
    def fetch(self, pair: str, market_type: str, interval: str = '1min', now=None) -> dict:
        raise FeedUnavailable('no verified broker-compatible feed available')
