"""LoopNet.com scraper — businesses with real estate components."""

from datetime import datetime
from typing import Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from loguru import logger

from src.models import Business
from src.scrapers.base import BaseScraper
from src.scrapers.registry import register_scraper

STATE_SLUGS = {
    "NV": "nevada", "TX": "texas", "NC": "north-carolina",
    "AZ": "arizona", "UT": "utah", "GA": "georgia",
}


@register_scraper
class LoopNetScraper(BaseScraper):
    SOURCE_NAME = "loopnet"
    BASE_URL = "https://www.loopnet.com"
    TIER = "marketplace"
    USE_PROXY = True  # CoStar WAF requires residential proxy

    def scrape(self, states=None, min_cash_flow=None, max_pages=5) -> list[Business]:
        states = states or list(STATE_SLUGS.keys())
        all_listings: list[Business] = []
        for state_code in states:
            slug = STATE_SLUGS.get(state_code.upper())
            if not slug: continue
            logger.info(f"[{self.SOURCE_NAME}] Scraping {state_code}...")
            for page in range(1, max_pages + 1):
                url = f"{self.BASE_URL}/biz/{slug}/businesses-for-sale/"
                if page > 1: url += f"?page={page}"
                html = self._fetch(url)
                if not html: break
                listing_urls = self._parse_search_results(html)
                if not listing_urls: break
                for lu in listing_urls:
                    full = urljoin(self.BASE_URL, lu)
                    detail = self._fetch(full)
                    if detail:
                        b = self._parse_listing_page(detail, full)
                        if b: all_listings.append(b)
        self._log_results(all_listings)
        return all_listings

    def _parse_search_results(self, html: str) -> list[str]:
        soup = BeautifulSoup(html, "lxml")
        urls = []
        for a in soup.select("a.listing-link, .listing a, article a"):
            href = a.get("href", "")
            if href and "/listing/" in href and href not in urls:
                urls.append(href)
        return urls

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        try:
            soup = BeautifulSoup(html, "lxml")
            title = soup.select_one("h1")
            title = title.get_text(strip=True) if title else "Unknown"
            desc = soup.select_one(".listing-description, .description")
            description = desc.get_text(strip=True) if desc else ""
            return Business(
                source=self.SOURCE_NAME, source_url=url, title=title,
                asking_price=self._pd(self._ff(soup, "Price")),
                revenue=self._pd(self._ff(soup, "Revenue")),
                cash_flow=self._pd(self._ff(soup, "Cash Flow")),
                industry=self._ff(soup, "Property Type") or self._ff(soup, "Category"),
                description=description, real_estate_included=True,
                scraped_at=datetime.utcnow(), raw_data={"source_url": url},
            )
        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Failed to parse {url}: {e}")
            return None

    def _ff(self, soup, label):
        for dt in soup.find_all("dt"):
            if label.lower() in dt.get_text(strip=True).lower():
                dd = dt.find_next_sibling("dd")
                if dd: return dd.get_text(strip=True)
        return None

    @staticmethod
    def _pd(text):
        if not text: return None
        try: return float(text.replace("$","").replace(",","").strip())
        except ValueError: return None
