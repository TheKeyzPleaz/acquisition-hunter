"""Acquire.com scraper (API-based for SaaS/tech businesses)."""

from datetime import datetime
from typing import Optional

from loguru import logger

from src.models import Business
from src.scrapers.base import APIBaseScraper
from src.scrapers.registry import register_scraper


@register_scraper
class AcquireScraper(APIBaseScraper):
    SOURCE_NAME = "acquire"
    BASE_URL = "https://acquire.com"
    TIER = "marketplace"

    def scrape(self, states=None, min_cash_flow=None, max_pages=5) -> list[Business]:
        min_cash_flow = min_cash_flow or 150_000
        all_listings: list[Business] = []
        for page in range(1, max_pages + 1):
            url = f"{self.BASE_URL}/api/startups?revenue_min={int(min_cash_flow)}&page={page}"
            data = self._fetch_json(url)
            if not data:
                break
            items = data.get("data", data.get("startups", []))
            if not items:
                break
            for item in items:
                b = self._parse_item(item)
                if b:
                    all_listings.append(b)
            logger.info(f"[{self.SOURCE_NAME}] Page {page}: {len(items)} listings")
        self._log_results(all_listings)
        return all_listings

    def _parse_item(self, item: dict) -> Optional[Business]:
        try:
            title = item.get("title") or item.get("name", "Unknown")
            slug = item.get("slug", item.get("id", ""))
            url = f"{self.BASE_URL}/startup/{slug}" if slug else self.BASE_URL
            return Business(
                source=self.SOURCE_NAME, source_url=url, title=title,
                asking_price=self._safe_float(item.get("asking_price")),
                revenue=self._safe_float(item.get("revenue") or item.get("arr")),
                cash_flow=self._safe_float(item.get("profit") or item.get("net_profit")),
                industry=item.get("category") or "SaaS/Tech",
                description=item.get("description", ""),
                employees=self._safe_int(item.get("team_size")),
                scraped_at=datetime.utcnow(), raw_data=item,
            )
        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Parse error: {e}")
            return None

    def _parse_search_results(self, html: str) -> list[str]:
        return []

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        return None

    @staticmethod
    def _safe_float(val):
        if val is None: return None
        try: return float(val)
        except (ValueError, TypeError): return None

    @staticmethod
    def _safe_int(val):
        if val is None: return None
        try: return int(val)
        except (ValueError, TypeError): return None
