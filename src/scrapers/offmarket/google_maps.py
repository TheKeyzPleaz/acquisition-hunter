"""Google Maps business scraper — service businesses with high reviews."""

from datetime import datetime
from typing import Optional

from bs4 import BeautifulSoup
from loguru import logger

from src.models import Business
from src.scrapers.base import BaseScraper
from src.scrapers.registry import register_scraper

STATE_CITIES = {
    "NV": ["Las Vegas", "Reno"], "TX": ["Houston", "Austin", "Dallas", "San Antonio"],
    "NC": ["Charlotte", "Raleigh"], "AZ": ["Phoenix", "Tucson"],
    "UT": ["Salt Lake City"], "GA": ["Atlanta"],
}

SEARCH_CATEGORIES = [
    "HVAC companies", "plumbing companies", "landscaping companies",
    "auto repair shops", "cleaning companies",
]


@register_scraper
class GoogleMapsScraper(BaseScraper):
    SOURCE_NAME = "google_maps"
    BASE_URL = "https://www.google.com/maps"
    TIER = "offmarket"

    def scrape(self, states=None, min_cash_flow=None, max_pages=3) -> list[Business]:
        states = states or list(STATE_CITIES.keys())
        all_listings: list[Business] = []
        self._start_browser()
        try:
            for sc in states:
                cities = STATE_CITIES.get(sc.upper(), [])
                for city in cities:
                    for category in SEARCH_CATEGORIES:
                        query = f"{category} in {city}, {sc}"
                        logger.info(f"[{self.SOURCE_NAME}] Searching: {query}")
                        try:
                            page = self._context.new_page()
                            search_url = f"{self.BASE_URL}/search/{query.replace(' ', '+')}"
                            page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
                            page.wait_for_timeout(3000)
                            # Scroll to load results
                            for _ in range(3):
                                page.mouse.wheel(0, 500)
                                page.wait_for_timeout(1000)
                            html = page.content()
                            page.close()
                            results = self._parse_search_results(html)
                            for r in results:
                                b = self._result_to_business(r, sc, city, category)
                                if b: all_listings.append(b)
                        except Exception as e:
                            logger.error(f"[{self.SOURCE_NAME}] Search error for '{query}': {e}")
        finally:
            self._stop_browser()
        self._log_results(all_listings)
        return all_listings

    def _parse_search_results(self, html: str) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        results = []
        for item in soup.select("[data-business-id], .Nv2PK, a[href*='maps/place']"):
            name = item.get_text(strip=True)[:100]
            href = item.get("href", "")
            if name:
                results.append({"name": name, "url": href})
        return results

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        return None

    def _result_to_business(self, result: dict, state: str, city: str, category: str) -> Optional[Business]:
        try:
            return Business(
                source=self.SOURCE_NAME,
                source_url=result.get("url") or self.BASE_URL,
                title=result["name"],
                description=f"Found via Google Maps search: {category} in {city}, {state}",
                industry=category, location_state=state, location_city=city,
                scraped_at=datetime.utcnow(), raw_data=result,
            )
        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Parse error: {e}")
            return None
