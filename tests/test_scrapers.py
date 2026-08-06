"""Tests for scraper implementations."""

import json
from pathlib import Path

from src.models import Business
from src.scrapers.marketplace.bizbuysell import BizBuySellScraper
from src.scrapers.marketplace.bizquest import BizQuestScraper
from src.scrapers.marketplace.businessbroker import BusinessBrokerScraper


SAMPLE_DATA_PATH = Path(__file__).parent.parent / "data" / "sample_listings.json"


def _load_sample_listings() -> list[dict]:
    with open(SAMPLE_DATA_PATH) as f:
        return json.load(f)


class TestBizBuySellScraper:
    def test_parse_dollar(self):
        assert BizBuySellScraper._parse_dollar("$1,200,000") == 1200000.0
        assert BizBuySellScraper._parse_dollar("$650,000") == 650000.0
        assert BizBuySellScraper._parse_dollar(None) is None
        assert BizBuySellScraper._parse_dollar("N/A") is None

    def test_parse_int(self):
        assert BizBuySellScraper._parse_int("15") == 15
        assert BizBuySellScraper._parse_int("2004") == 2004
        assert BizBuySellScraper._parse_int(None) is None

    def test_parse_location(self):
        city, state = BizBuySellScraper._parse_location("Austin, TX")
        assert city == "Austin"
        assert state == "TX"

        city, state = BizBuySellScraper._parse_location("")
        assert city is None
        assert state is None

    def test_source_name(self):
        scraper = BizBuySellScraper()
        assert scraper.SOURCE_NAME == "bizbuysell"


class TestBizQuestScraper:
    def test_source_name(self):
        scraper = BizQuestScraper()
        assert scraper.SOURCE_NAME == "bizquest"

    def test_parse_dollar(self):
        assert BizQuestScraper._parse_dollar("$350,000") == 350000.0


class TestBusinessBrokerScraper:
    def test_source_name(self):
        scraper = BusinessBrokerScraper()
        assert scraper.SOURCE_NAME == "businessbroker"


class TestSampleData:
    def test_sample_listings_load_as_business(self):
        """Verify sample data can be parsed into Business objects."""
        samples = _load_sample_listings()
        assert len(samples) == 5

        for data in samples:
            business = Business(**data)
            assert business.title
            assert business.source
            assert business.source_url
            assert business.description
