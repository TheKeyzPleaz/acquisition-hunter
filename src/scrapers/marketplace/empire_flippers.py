"""Empire Flippers marketplace scraper (Playwright-based, requires login)."""

from datetime import datetime
from typing import Optional

from bs4 import BeautifulSoup
from loguru import logger

from src.models import Business
from src.scrapers.base import BaseScraper
from src.scrapers.registry import register_scraper


@register_scraper
class EmpireFlippersScraper(BaseScraper):
    SOURCE_NAME = "empire_flippers"
    BASE_URL = "https://empireflippers.com"
    TIER = "marketplace"

    def scrape(self, states=None, min_cash_flow=None, max_pages=5) -> list[Business]:
        all_listings: list[Business] = []
        for page in range(1, max_pages + 1):
            url = f"{self.BASE_URL}/marketplace/?page={page}"
            html = self._fetch(url)
            if not html:
                break
            listing_urls = self._parse_search_results(html)
            if not listing_urls:
                break
            for lu in listing_urls:
                full_url = lu if lu.startswith("http") else f"{self.BASE_URL}{lu}"
                detail = self._fetch(full_url)
                if detail:
                    b = self._parse_listing_page(detail, full_url)
                    if b:
                        all_listings.append(b)
            logger.info(f"[{self.SOURCE_NAME}] Page {page}: {len(listing_urls)} listings")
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
            desc = soup.select_one(".listing-description, .description")
            description = desc.get_text(strip=True) if desc else ""
            return Business(
                source=self.SOURCE_NAME, source_url=url, title=title,
                asking_price=self._parse_dollar(self._find_field(soup, "Listing Price")),
                revenue=self._parse_dollar(self._find_field(soup, "Revenue")),
                cash_flow=self._parse_dollar(self._find_field(soup, "Net Profit")),
                industry=self._find_field(soup, "Monetization") or self._find_field(soup, "Niche"),
                description=description,
                scraped_at=datetime.utcnow(), raw_data={"source_url": url},
            )
        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Failed to parse {url}: {e}")
            return None

    def _find_field(self, soup, label):
        for dt in soup.find_all("dt"):
            if label.lower() in dt.get_text(strip=True).lower():
                dd = dt.find_next_sibling("dd")
                if dd: return dd.get_text(strip=True)
        for elem in soup.find_all(string=lambda t: t and label.lower() in t.lower()):
            p = elem.parent
            if p:
                sib = p.find_next_sibling()
                if sib: return sib.get_text(strip=True)
        return None

    @staticmethod
    def _parse_dollar(text):
        if not text: return None
        try: return float(text.replace("$","").replace(",","").strip())
        except ValueError: return None
