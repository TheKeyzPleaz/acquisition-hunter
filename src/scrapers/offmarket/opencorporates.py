"""OpenCorporates API scraper — aggregated corporate filings."""

from datetime import datetime
from typing import Optional

from loguru import logger

from src.models import Business
from src.scrapers.base import APIBaseScraper
from src.scrapers.registry import register_scraper

STATE_JURISDICTIONS = {
    "NV": "us_nv", "TX": "us_tx", "NC": "us_nc",
    "AZ": "us_az", "UT": "us_ut", "GA": "us_ga",
}


@register_scraper
class OpenCorporatesScraper(APIBaseScraper):
    SOURCE_NAME = "opencorporates"
    BASE_URL = "https://api.opencorporates.com/v0.4"
    TIER = "offmarket"

    def scrape(self, states=None, min_cash_flow=None, max_pages=5) -> list[Business]:
        states = states or list(STATE_JURISDICTIONS.keys())
        all_listings: list[Business] = []
        for sc in states:
            jurisdiction = STATE_JURISDICTIONS.get(sc.upper())
            if not jurisdiction: continue
            logger.info(f"[{self.SOURCE_NAME}] Searching {sc}...")
            for page in range(1, max_pages + 1):
                url = (
                    f"{self.BASE_URL}/companies/search?"
                    f"jurisdiction_code={jurisdiction}"
                    f"&current_status=Active&page={page}"
                )
                data = self._fetch_json(url)
                if not data: break
                companies = data.get("results", {}).get("companies", [])
                if not companies: break
                for co in companies:
                    b = self._company_to_business(co.get("company", co), sc)
                    if b: all_listings.append(b)
                logger.info(f"[{self.SOURCE_NAME}] Page {page}: {len(companies)} companies")
        self._log_results(all_listings)
        return all_listings

    def _company_to_business(self, co: dict, state: str) -> Optional[Business]:
        try:
            name = co.get("name", "Unknown")
            oc_url = co.get("opencorporates_url", "")
            return Business(
                source=self.SOURCE_NAME, source_url=oc_url or self.BASE_URL,
                title=name,
                description=f"Active {state} entity: {name}. Type: {co.get('company_type', 'N/A')}. "
                            f"Incorporated: {co.get('incorporation_date', 'N/A')}.",
                location_state=state,
                year_established=self._parse_year(co.get("incorporation_date")),
                scraped_at=datetime.utcnow(), raw_data=co,
            )
        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Parse error: {e}")
            return None

    def _parse_search_results(self, html: str) -> list[str]:
        return []

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        return None

    @staticmethod
    def _parse_year(date_str):
        if not date_str: return None
        try: return int(date_str[:4])
        except (ValueError, IndexError): return None
