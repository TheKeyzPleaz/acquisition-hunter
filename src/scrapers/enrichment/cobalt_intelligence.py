"""Cobalt Intelligence API — unified Secretary of State lookups."""

import os
from datetime import datetime
from typing import Optional

from loguru import logger

from src.models import Business
from src.scrapers.base import APIBaseScraper
from src.scrapers.registry import register_scraper


@register_scraper
class CobaltIntelligenceEnricher(APIBaseScraper):
    SOURCE_NAME = "cobalt_intelligence"
    BASE_URL = "https://apigateway.cobaltintelligence.com/v1"
    TIER = "enrichment"

    def __init__(self, delay_seconds: float = 1.0, **kwargs):
        super().__init__(delay_seconds=delay_seconds, **kwargs)
        self.api_key = os.environ.get("COBALT_API_KEY", "")

    def enrich(self, business: Business) -> Business:
        """Enrich a Business with Secretary of State entity details."""
        if not self.api_key:
            logger.warning(f"[{self.SOURCE_NAME}] No API key set (COBALT_API_KEY)")
            return business

        state = business.location_state
        if not state:
            return business

        query = business.title
        url = f"{self.BASE_URL}/secretary-of-state/search?state={state}&query={query}"
        headers = {"x-api-key": self.api_key}

        try:
            data = self._fetch_json(url, headers=headers)
            if not data:
                return business

            results = data.get("results", [])
            if not results:
                return business

            match = results[0]
            if business.year_established is None:
                date_str = match.get("formation_date") or match.get("date_of_incorporation")
                if date_str:
                    try: business.year_established = int(date_str[:4])
                    except (ValueError, IndexError): pass

            # Get registered agent info as potential contact
            agent = match.get("registered_agent", {})
            if business.broker_name is None and agent.get("name"):
                business.broker_name = agent["name"]

            logger.info(f"[{self.SOURCE_NAME}] Enriched: {business.title}")
        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Enrichment error for {business.title}: {e}")

        return business

    def scrape(self, states=None, min_cash_flow=None, max_pages=5) -> list[Business]:
        return []  # Enrichment only

    def _parse_search_results(self, html: str) -> list[str]:
        return []

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        return None
