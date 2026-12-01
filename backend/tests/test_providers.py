import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from market_data import FeedUnavailable
from providers import MarketDataProvider, TwelveDataResearchProvider, UnavailableProvider


class ProviderTests(unittest.TestCase):
    def test_contract_is_abstract_and_default_has_no_data(self):
        with self.assertRaises(TypeError):
            MarketDataProvider()
        with self.assertRaises(FeedUnavailable):
            UnavailableProvider().fetch('EUR/USD', 'NORMAL', '1min')

    def test_research_provider_rejects_otc_and_missing_key(self):
        provider = TwelveDataResearchProvider()
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(FeedUnavailable):
                provider.fetch('EUR/USD', 'NORMAL')
            with self.assertRaises(FeedUnavailable):
                provider.fetch('EUR/USD', 'OTC')


if __name__ == '__main__':
    unittest.main()
