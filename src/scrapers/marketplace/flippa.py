"""Flippa.com scraper (API-based)."""

import json
from datetime import datetime
from typing import Optional

from loguru import logger

from src.models import Business
from src.scrapers.base import APIBaseScraper
from src.scrapers.registry import register_scraper


@register_scraper
class FlippaScraper(APIBaseScraper):
    SOURCE_NAME = "flippa"
    BASE_URL = "https://flippa.com"
    TIER = "marketplace"

    def scrape(self, states=None, min_cash_flow=None, max_pages=5) -> list[Business]:
        min_cash_flow = min_cash_flow or 150_000
        all_listings: list[Business] = []
        for page in range(1, max_pages + 1):
            url = (
                f"{self.BASE_URL}/search?"
                f"filter[property_type]=website,established_website,saas,ecommerce"
                f"&filter[revenue][min]={int(min_cash_flow)}"
                f"&page={page}"
            )
            data = self._fetch_json(url)
            if not data:
                break
            listings = data.get("data", [])
            if not listings:
                break
            for item in listings:
                b = self._parse_item(item)
                if b:
                    all_listings.append(b)
            logger.info(f"[{self.SOURCE_NAME}] Page {page}: {len(listings)} listings")
        self._log_results(all_listings)
        return all_listings

    def _parse_item(self, item: dict) -> Optional[Business]:
        try:
            attrs = item.get("attributes", item)
            title = attrs.get("title", "Unknown")
            url = attrs.get("url") or f"{self.BASE_URL}/item/{item.get('id', '')}"
            return Business(
                source=self.SOURCE_NAME, source_url=url, title=title,
                asking_price=self._safe_float(attrs.get("price")),
                revenue=self._safe_float(attrs.get("revenue")),
                cash_flow=self._safe_float(attrs.get("profit")),
                industry=attrs.get("property_type"),
                description=attrs.get("description", ""),
                seller_financing=False,
                scraped_at=datetime.utcnow(),
                raw_data=attrs,
            )
        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Parse error: {e}")
            return None

    def _parse_search_results(self, html: str) -> list[str]:
        return []

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        return None

    @staticmethod
    def _safe_float(val) -> Optional[float]:
        if val is None: return None
        try: return float(val)
        except (ValueError, TypeError): return None
