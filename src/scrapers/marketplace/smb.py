"""SMB.co marketplace scraper."""

from datetime import datetime
from typing import Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from loguru import logger

from src.models import Business
from src.scrapers.base import BaseScraper
from src.scrapers.registry import register_scraper


@register_scraper
class SMBScraper(BaseScraper):
    SOURCE_NAME = "smb"
    BASE_URL = "https://smb.co"
    TIER = "marketplace"

    def scrape(self, states=None, min_cash_flow=None, max_pages=5) -> list[Business]:
        all_listings: list[Business] = []
        for page in range(1, max_pages + 1):
            url = f"{self.BASE_URL}/listings/?page={page}"
            html = self._fetch(url)
            if not html:
                break
            listing_urls = self._parse_search_results(html)
            if not listing_urls:
                break
            for lu in listing_urls:
                full = urljoin(self.BASE_URL, lu)
                detail = self._fetch(full)
                if detail:
                    b = self._parse_listing_page(detail, full)
                    if b:
                        all_listings.append(b)
        self._log_results(all_listings)
        return all_listings

    def _parse_search_results(self, html: str) -> list[str]:
        soup = BeautifulSoup(html, "lxml")
        urls = []
        for a in soup.select("a.listing-card, .listing a, h3 a"):
            href = a.get("href", "")
            if href and "/listing/" in href and href not in urls:
                urls.append(href)
        return urls

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        try:
            soup = BeautifulSoup(html, "lxml")
            title = soup.select_one("h1")
            title = title.get_text(strip=True) if title else "Unknown"
            desc = soup.select_one(".description, .listing-description")
            description = desc.get_text(strip=True) if desc else ""
            text_lower = (description + html).lower()
            return Business(
                source=self.SOURCE_NAME, source_url=url, title=title,
                asking_price=self._pd(self._ff(soup, "Price")),
                revenue=self._pd(self._ff(soup, "Revenue")),
                cash_flow=self._pd(self._ff(soup, "Cash Flow")),
                industry=self._ff(soup, "Industry"),
                location_state=self._pl(self._ff(soup, "Location") or "")[1],
                location_city=self._pl(self._ff(soup, "Location") or "")[0],
                description=description,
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
    def _pd(text):
        if not text: return None
        try: return float(text.replace("$","").replace(",","").strip())
        except ValueError: return None

    @staticmethod
    def _pl(text):
        if not text: return None, None
        parts = [p.strip() for p in text.split(",")]
        if len(parts) >= 2: return parts[0], parts[-1].upper()[:2]
        return None, None
