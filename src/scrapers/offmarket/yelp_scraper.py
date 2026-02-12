"""Yelp business scraper — established businesses with high ratings."""

from datetime import datetime
from typing import Optional

from bs4 import BeautifulSoup
from loguru import logger

from src.models import Business
from src.scrapers.base import BaseScraper
from src.scrapers.registry import register_scraper

STATE_CITIES = {
    "NV": ["Las Vegas", "Reno"], "TX": ["Houston", "Austin", "Dallas"],
    "NC": ["Charlotte", "Raleigh"], "AZ": ["Phoenix", "Tucson"],
    "UT": ["Salt Lake City"], "GA": ["Atlanta"],
}

SEARCH_CATEGORIES = [
    "HVAC", "plumbing", "landscaping", "auto repair", "cleaning services",
]


@register_scraper
class YelpScraper(BaseScraper):
    SOURCE_NAME = "yelp"
    BASE_URL = "https://www.yelp.com"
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
                        logger.info(f"[{self.SOURCE_NAME}] Searching: {category} in {city}, {sc}")
                        try:
                            page = self._context.new_page()
                            url = f"{self.BASE_URL}/search?find_desc={category.replace(' ', '+')}&find_loc={city.replace(' ', '+')}+{sc}"
                            page.goto(url, wait_until="domcontentloaded", timeout=30000)
                            page.wait_for_timeout(2000)
                            html = page.content()
                            page.close()
                            results = self._parse_search_results(html)
                            for r in results:
                                b = self._result_to_business(r, sc, city, category)
                                if b: all_listings.append(b)
                        except Exception as e:
                            logger.error(f"[{self.SOURCE_NAME}] Search error: {e}")
        finally:
            self._stop_browser()
        self._log_results(all_listings)
        return all_listings

    def _parse_search_results(self, html: str) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        results = []
        for item in soup.select("a.css-19v1rkv, h3 a, .businessName a"):
            name = item.get_text(strip=True)
            href = item.get("href", "")
            if name and "/biz/" in href:
                full_url = href if href.startswith("http") else f"{self.BASE_URL}{href}"
                if full_url not in [r.get("url") for r in results]:
                    results.append({"name": name, "url": full_url})
        return results

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        return None

    def _result_to_business(self, result: dict, state: str, city: str, category: str) -> Optional[Business]:
        try:
            return Business(
                source=self.SOURCE_NAME,
                source_url=result.get("url", self.BASE_URL),
                title=result["name"],
                description=f"Found via Yelp search: {category} in {city}, {state}",
                industry=category, location_state=state, location_city=city,
                scraped_at=datetime.utcnow(), raw_data=result,
            )
        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Parse error: {e}")
            return None
