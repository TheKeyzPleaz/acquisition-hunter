"""Transworld Business Advisors scraper."""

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
class TransworldScraper(BaseScraper):
    SOURCE_NAME = "transworld"
    BASE_URL = "https://www.tworld.com"
    TIER = "marketplace"

    def scrape(self, states=None, min_cash_flow=None, max_pages=5) -> list[Business]:
        states = states or list(STATE_SLUGS.keys())
        all_listings: list[Business] = []
        for sc in states:
            slug = STATE_SLUGS.get(sc.upper())
            if not slug: continue
            logger.info(f"[{self.SOURCE_NAME}] Scraping {sc}...")
            for page in range(1, max_pages + 1):
                url = f"{self.BASE_URL}/listings/?state={slug}"
                if page > 1: url += f"&page={page}"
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
        for a in soup.select("a.listing-link, .listing a, h3 a"):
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
            loc = self._ff(soup, "Location") or ""
            text_lower = (description + html).lower()
            return Business(
                source=self.SOURCE_NAME, source_url=url, title=title,
                asking_price=self._pd(self._ff(soup, "Price")),
                revenue=self._pd(self._ff(soup, "Revenue")),
                cash_flow=self._pd(self._ff(soup, "Cash Flow")),
                industry=self._ff(soup, "Industry"),
                location_city=self._pl(loc)[0], location_state=self._pl(loc)[1],
                description=description,
                is_franchise="franchise" in text_lower and "not a franchise" not in text_lower,
                seller_financing="seller financing" in text_lower,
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
    def _pd(t):
        if not t: return None
        try: return float(t.replace("$","").replace(",","").strip())
        except ValueError: return None

    @staticmethod
    def _pl(t):
        if not t: return None, None
        p = [x.strip() for x in t.split(",")]
        if len(p) >= 2: return p[0], p[-1].upper()[:2]
        return None, None
