"""BusinessesForSale.com scraper."""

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
class BusinessesForSaleScraper(BaseScraper):
    SOURCE_NAME = "businessesforsale"
    BASE_URL = "https://us.businessesforsale.com"
    TIER = "marketplace"
    USE_PROXY = True  # WAF protection — needs residential proxy

    def scrape(self, states=None, min_cash_flow=None, max_pages=5) -> list[Business]:
        states = states or list(STATE_SLUGS.keys())
        min_cash_flow = min_cash_flow or 150_000
        all_listings: list[Business] = []
        for state_code in states:
            slug = STATE_SLUGS.get(state_code.upper())
            if not slug:
                continue
            logger.info(f"[{self.SOURCE_NAME}] Scraping {state_code}...")
            for page in range(1, max_pages + 1):
                url = f"{self.BASE_URL}/search/businesses-for-sale/{slug}/?cashflowMin={int(min_cash_flow)}&page={page}"
                html = self._fetch(url)
                if not html:
                    break
                listing_urls = self._parse_search_results(html)
                if not listing_urls:
                    break
                for lu in listing_urls:
                    detail = self._fetch(urljoin(self.BASE_URL, lu))
                    if detail:
                        b = self._parse_listing_page(detail, urljoin(self.BASE_URL, lu))
                        if b:
                            all_listings.append(b)
        self._log_results(all_listings)
        return all_listings

    def _parse_search_results(self, html: str) -> list[str]:
        soup = BeautifulSoup(html, "lxml")
        urls = []
        for a in soup.select("a.listing-title, .listing-item a, h3 a, h2 a"):
            href = a.get("href", "")
            if href and "/listing/" in href:
                if href not in urls:
                    urls.append(href)
        return urls

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        try:
            soup = BeautifulSoup(html, "lxml")
            title = (soup.select_one("h1") or soup.select_one(".listing-title"))
            title = title.get_text(strip=True) if title else "Unknown"
            desc = soup.select_one(".listing-description, .description, #description")
            description = desc.get_text(strip=True) if desc else ""
            text_lower = (description + " " + html).lower()
            return Business(
                source=self.SOURCE_NAME, source_url=url, title=title,
                asking_price=self._parse_dollar(self._find_field(soup, "Asking Price")),
                revenue=self._parse_dollar(self._find_field(soup, "Revenue")),
                cash_flow=self._parse_dollar(self._find_field(soup, "Cash Flow")),
                ebitda=self._parse_dollar(self._find_field(soup, "EBITDA")),
                industry=self._find_field(soup, "Industry") or self._find_field(soup, "Category"),
                location_state=self._parse_location(self._find_field(soup, "Location") or "")[1],
                location_city=self._parse_location(self._find_field(soup, "Location") or "")[0],
                description=description,
                broker_name=self._find_field(soup, "Broker"),
                year_established=self._parse_int(self._find_field(soup, "Established")),
                employees=self._parse_int(self._find_field(soup, "Employees")),
                is_franchise="franchise" in text_lower and "not a franchise" not in text_lower,
                real_estate_included="real estate included" in text_lower,
                seller_financing="seller financing" in text_lower or "owner financing" in text_lower,
                scraped_at=datetime.utcnow(), raw_data={"source_url": url},
            )
        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Failed to parse {url}: {e}")
            return None

    def _find_field(self, soup, label):
        for dt in soup.find_all("dt"):
            if label.lower() in dt.get_text(strip=True).lower():
                dd = dt.find_next_sibling("dd")
                if dd:
                    return dd.get_text(strip=True)
        for elem in soup.find_all(string=lambda t: t and label.lower() in t.lower()):
            parent = elem.parent
            if parent:
                sib = parent.find_next_sibling()
                if sib:
                    return sib.get_text(strip=True)
        return None

    @staticmethod
    def _parse_dollar(text):
        if not text: return None
        try: return float(text.replace("$","").replace(",","").strip())
        except ValueError: return None

    @staticmethod
    def _parse_int(text):
        if not text: return None
        d = "".join(c for c in text if c.isdigit())
        return int(d) if d else None

    @staticmethod
    def _parse_location(text):
        if not text: return None, None
        parts = [p.strip() for p in text.split(",")]
        if len(parts) >= 2: return parts[0], parts[-1].strip().upper()[:2]
        return None, None
