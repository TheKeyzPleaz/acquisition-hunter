"""Arizona Corporation Commission business entity scraper."""

from datetime import datetime
from typing import Optional

from bs4 import BeautifulSoup
from loguru import logger

from src.models import Business
from src.scrapers.base import BaseScraper
from src.scrapers.registry import register_scraper


@register_scraper
class SoSArizonaScraper(BaseScraper):
    SOURCE_NAME = "sos_arizona"
    BASE_URL = "https://ecorp.azcc.gov/EntitySearch/Index"
    TIER = "offmarket"

    def scrape(self, states=None, min_cash_flow=None, max_pages=5) -> list[Business]:
        all_listings: list[Business] = []
        self._start_browser()
        try:
            for page_num in range(1, max_pages + 1):
                try:
                    page = self._context.new_page()
                    page.goto(self.BASE_URL, wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(2000)
                    search = page.query_selector("#EntityName, input[name='EntityName'], input[type='text']")
                    if search: search.fill("*")
                    status = page.query_selector("#Status, select[name='Status']")
                    if status: page.select_option("#Status, select[name='Status']", "Active")
                    submit = page.query_selector("input[type='submit'], button[type='submit']")
                    if submit:
                        submit.click()
                        page.wait_for_timeout(3000)
                    html = page.content()
                    page.close()
                    entities = self._parse_search_results(html)
                    if not entities: break
                    for entity in entities:
                        b = self._entity_to_business(entity)
                        if b: all_listings.append(b)
                except Exception as e:
                    logger.error(f"[{self.SOURCE_NAME}] Page {page_num} error: {e}")
                    break
        finally:
            self._stop_browser()
        self._log_results(all_listings)
        return all_listings

    def _parse_search_results(self, html: str) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        entities = []
        for row in soup.select("table tr, .entity-row"):
            cells = row.find_all("td")
            if len(cells) >= 2:
                name = cells[0].get_text(strip=True)
                if name:
                    entities.append({"name": name, "entity_id": cells[1].get_text(strip=True) if len(cells) > 1 else ""})
        return entities

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        return None

    def _entity_to_business(self, entity: dict) -> Optional[Business]:
        try:
            return Business(
                source=self.SOURCE_NAME,
                source_url=f"{self.BASE_URL}?id={entity.get('entity_id', '')}",
                title=entity["name"], description=f"Active AZ entity: {entity['name']}",
                location_state="AZ", scraped_at=datetime.utcnow(), raw_data=entity,
            )
        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Entity parse error: {e}")
            return None
