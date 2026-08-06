"""ClearlyAcquired.com scraper — AI-driven acquisition marketplace.

Listings live at app.clearlyacquired.com and are loaded dynamically via JS.
We use Playwright to wait for content to render, then parse the DOM.
"""

import re
from datetime import datetime
from typing import Optional

from bs4 import BeautifulSoup
from loguru import logger

from src.models import Business
from src.scrapers.base import BaseScraper
from src.scrapers.registry import register_scraper

STATE_SLUGS = {
    "NV": "Nevada", "TX": "Texas", "NC": "North-Carolina",
    "AZ": "Arizona", "UT": "Utah", "GA": "Georgia",
}


@register_scraper
class ClearlyAcquiredScraper(BaseScraper):
    SOURCE_NAME = "clearly_acquired"
    BASE_URL = "https://app.clearlyacquired.com"
    TIER = "marketplace"

    def _fetch_with_wait(self, url: str, wait_selector: str = None, wait_ms: int = 8000) -> Optional[str]:
        """Fetch a page and wait for JS content to render."""
        self._start_browser()
        page = None
        try:
            self._random_delay()
            page = self._context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            if wait_selector:
                try:
                    page.wait_for_selector(wait_selector, timeout=15000)
                except Exception:
                    pass  # Selector might not appear, continue anyway
            # Give JS extra time to populate
            page.wait_for_timeout(wait_ms)
            html = page.content()
            page.close()
            return html
        except Exception as e:
            logger.warning(f"[{self.SOURCE_NAME}] Error fetching {url}: {e}")
            if page and not page.is_closed():
                page.close()
            return None

    def scrape(self, states=None, min_cash_flow=None, max_pages=3) -> list[Business]:
        states = states or list(STATE_SLUGS.keys())
        all_listings: list[Business] = []
        for sc in states:
            state_name = STATE_SLUGS.get(sc.upper())
            if not state_name:
                continue
            logger.info(f"[{self.SOURCE_NAME}] Scraping {sc}...")
            for page_num in range(1, max_pages + 1):
                url = f"{self.BASE_URL}/listings/business-for-sale/{state_name}"
                if page_num > 1:
                    url += f"?page={page_num}"
                html = self._fetch_with_wait(
                    url,
                    wait_selector="a[href*='/listings/business-for-sale/'], .listing-card, .v-card",
                )
                if not html:
                    break
                listing_urls = self._parse_search_results(html)
                if not listing_urls:
                    logger.info(f"[{self.SOURCE_NAME}] No listings on page {page_num} for {sc}")
                    break
                logger.info(f"[{self.SOURCE_NAME}] {sc} page {page_num}: {len(listing_urls)} listings")
                for lu in listing_urls:
                    if self.should_skip(lu):
                        continue
                    detail = self._fetch_with_wait(lu, wait_selector="h1, .listing-title, .v-card-title")
                    if detail:
                        b = self._parse_listing_page(detail, lu)
                        if b:
                            all_listings.append(b)
        self._log_results(all_listings)
        return all_listings

    def _parse_search_results(self, html: str) -> list[str]:
        soup = BeautifulSoup(html, "lxml")
        urls = []
        # Listing URLs: /listings/business-for-sale/{state}/{id}
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if re.search(r"/listings/business-for-sale/[\w-]+/\d+", href):
                full = href if href.startswith("http") else f"{self.BASE_URL}{href}"
                if full not in urls:
                    urls.append(full)
        return urls

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        try:
            soup = BeautifulSoup(html, "lxml")

            title_elem = soup.select_one("h1, .listing-title, .v-card-title")
            title = title_elem.get_text(strip=True) if title_elem else "Unknown"

            desc = soup.select_one(".listing-description, .description, .v-card-text")
            description = desc.get_text(strip=True) if desc else ""

            text = soup.get_text()
            text_lower = text.lower()

            asking_price = self._extract_dollar(text, ["asking price", "list price", "price:"])
            revenue = self._extract_dollar(text, ["revenue:", "annual revenue", "gross revenue"])
            cash_flow = self._extract_dollar(text, ["cash flow:", "ebitda:", "sde:", "net income"])
            ebitda = self._extract_dollar(text, ["ebitda:"])

            industry = self._find_field(soup, "Industry") or self._find_field(soup, "Category")
            location_state = self._find_field(soup, "State") or self._find_field(soup, "Location")
            broker_name = self._find_field(soup, "Broker") or self._find_field(soup, "Listed By")

            return Business(
                source=self.SOURCE_NAME,
                source_url=url,
                title=title,
                asking_price=asking_price,
                revenue=revenue,
                cash_flow=cash_flow,
                ebitda=ebitda,
                industry=industry,
                location_state=location_state,
                description=description,
                broker_name=broker_name,
                seller_financing="seller financing" in text_lower or "owner financing" in text_lower,
                scraped_at=datetime.utcnow(),
                raw_data={"source_url": url},
            )
        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Failed to parse {url}: {e}")
            return None

    def _extract_dollar(self, text: str, labels: list[str]) -> Optional[float]:
        text_lower = text.lower()
        for label in labels:
            idx = text_lower.find(label)
            if idx >= 0:
                after = text[idx:idx + 100]
                match = re.search(r"\$[\d,]+(?:\.\d+)?", after)
                if match:
                    return self._pd(match.group())
        return None

    def _find_field(self, soup, label):
        label_lower = label.lower()
        for dt in soup.find_all("dt"):
            if label_lower in dt.get_text(strip=True).lower():
                dd = dt.find_next_sibling("dd")
                if dd:
                    return dd.get_text(strip=True)
        for strong in soup.find_all(["strong", "b", "th", "label"]):
            if label_lower in strong.get_text(strip=True).lower():
                sib = strong.find_next_sibling()
                if sib:
                    text = sib.get_text(strip=True)
                    if text and len(text) < 200:
                        return text
        return None

    @staticmethod
    def _pd(t):
        if not t:
            return None
        try:
            return float(t.replace("$", "").replace(",", "").strip())
        except ValueError:
            return None
