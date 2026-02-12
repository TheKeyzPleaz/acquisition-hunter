"""Data Axle API enrichment — revenue estimates, employee counts, SIC codes."""

import os
from datetime import datetime
from typing import Optional

from loguru import logger

from src.models import Business
from src.scrapers.base import APIBaseScraper
from src.scrapers.registry import register_scraper


@register_scraper
class DataAxleEnricher(APIBaseScraper):
    SOURCE_NAME = "data_axle"
    BASE_URL = "https://api.data-axle.com/v1"
    TIER = "enrichment"

    def __init__(self, delay_seconds: float = 1.0, **kwargs):
        super().__init__(delay_seconds=delay_seconds, **kwargs)
        self.api_key = os.environ.get("DATA_AXLE_API_KEY", "")

    def enrich(self, business: Business) -> Business:
        """Enrich a Business object with revenue/employee data from Data Axle."""
        if not self.api_key:
            logger.warning(f"[{self.SOURCE_NAME}] No API key set (DATA_AXLE_API_KEY)")
            return business

        query = business.title
        state = business.location_state or ""
        url = f"{self.BASE_URL}/places/search?query={query}&state={state}"
        headers = {"Authorization": f"Bearer {self.api_key}"}

        try:
            data = self._fetch_json(url, headers=headers)
            if not data:
                return business

            results = data.get("documents", data.get("results", []))
            if not results:
                return business

            match = results[0]
            if business.revenue is None:
                rev = match.get("revenue_range") or match.get("estimated_revenue")
                if rev:
                    business.revenue = self._parse_revenue(rev)
            if business.employees is None:
                emp = match.get("employee_count") or match.get("employees")
                if emp:
                    try: business.employees = int(emp)
                    except (ValueError, TypeError): pass
            if business.industry is None:
                business.industry = match.get("primary_sic_description") or match.get("category")
            if business.year_established is None:
                yr = match.get("year_started") or match.get("year_established")
                if yr:
                    try: business.year_established = int(yr)
                    except (ValueError, TypeError): pass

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

    @staticmethod
    def _parse_revenue(val) -> Optional[float]:
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, str):
            cleaned = val.replace("$", "").replace(",", "").strip()
            # Handle ranges like "$1M-$5M"
            if "-" in cleaned:
                parts = cleaned.split("-")
                try:
                    low = float(parts[0].replace("M", "000000").replace("K", "000"))
                    return low
                except ValueError:
                    pass
            try:
                return float(cleaned)
            except ValueError:
                pass
        return None
