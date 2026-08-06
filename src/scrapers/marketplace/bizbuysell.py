"""BizBuySell.com scraper."""

from datetime import datetime
from typing import Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from loguru import logger

from src.models import Business
from src.scrapers.base import BaseScraper
from src.scrapers.registry import register_scraper


# State code to BizBuySell URL slug mapping
STATE_SLUGS = {
    "NV": "nevada",
    "TX": "texas",
    "NC": "north-carolina",
    "AZ": "arizona",
    "UT": "utah",
    "GA": "georgia",
}


@register_scraper
class BizBuySellScraper(BaseScraper):
    SOURCE_NAME = "bizbuysell"
    BASE_URL = "https://www.bizbuysell.com"
    USE_PROXY = True  # Akamai WAF requires residential proxy

    def scrape(
        self,
        states: Optional[list[str]] = None,
        min_cash_flow: Optional[float] = None,
        max_pages: int = 5,
    ) -> list[Business]:
        states = states or list(STATE_SLUGS.keys())
        min_cash_flow = min_cash_flow or 150_000
        all_listings: list[Business] = []

        for state_code in states:
            slug = STATE_SLUGS.get(state_code.upper())
            if not slug:
                logger.warning(f"[{self.SOURCE_NAME}] Unknown state code: {state_code}")
                continue

            logger.info(f"[{self.SOURCE_NAME}] Scraping {state_code}...")
            for page in range(1, max_pages + 1):
                search_url = self._build_search_url(slug, min_cash_flow, page)
                html = self._fetch(search_url)
                if not html:
                    break

                listing_urls = self._parse_search_results(html)
                if not listing_urls:
                    logger.info(f"[{self.SOURCE_NAME}] No more listings on page {page} for {state_code}")
                    break

                for listing_url in listing_urls:
                    full_url = urljoin(self.BASE_URL, listing_url)
                    detail_html = self._fetch(full_url)
                    if detail_html:
                        business = self._parse_listing_page(detail_html, full_url)
                        if business:
                            all_listings.append(business)

                logger.info(
                    f"[{self.SOURCE_NAME}] Page {page}/{max_pages} for {state_code}: "
                    f"{len(listing_urls)} listing URLs found"
                )

        self._log_results(all_listings)
        return all_listings

    def _build_search_url(self, state_slug: str, min_cash_flow: float, page: int) -> str:
        base = f"{self.BASE_URL}/{state_slug}-businesses-for-sale/"
        params = []
        if min_cash_flow:
            params.append(f"q_cf={int(min_cash_flow)}")
        if page > 1:
            params.append(f"pg={page}")
        if params:
            base += "?" + "&".join(params)
        return base

    def _parse_search_results(self, html: str) -> list[str]:
        """Extract listing detail page URLs from search results."""
        soup = BeautifulSoup(html, "lxml")
        urls = []

        # BizBuySell listing cards have links to detail pages
        for link in soup.select("a.diamond, a.featured, a.listing"):
            href = link.get("href", "")
            if href and "/Business-Opportunity/" in href:
                urls.append(href)

        # Fallback: look for listing title links
        if not urls:
            for link in soup.select(".listing-container a, .businessTitle a, h3 a"):
                href = link.get("href", "")
                if href and ("/Business-Opportunity/" in href or "/businesses-for-sale/" in href.lower()):
                    urls.append(href)

        # Deduplicate while preserving order
        seen = set()
        unique_urls = []
        for url in urls:
            if url not in seen:
                seen.add(url)
                unique_urls.append(url)

        return unique_urls

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        """Parse a single listing detail page."""
        try:
            soup = BeautifulSoup(html, "lxml")

            title = self._extract_text(soup, "h1") or "Unknown"

            # Financial details
            asking_price = self._parse_dollar(self._find_field(soup, "Asking Price"))
            revenue = self._parse_dollar(self._find_field(soup, "Gross Revenue"))
            cash_flow = self._parse_dollar(self._find_field(soup, "Cash Flow"))
            ebitda = self._parse_dollar(self._find_field(soup, "EBITDA"))

            # Description
            desc_elem = soup.select_one(".businessDescription, #businessDescription, .listing-description")
            description = desc_elem.get_text(strip=True) if desc_elem else ""

            # Location
            location_text = self._find_field(soup, "Location") or ""
            city, state = self._parse_location(location_text)

            # Other fields
            industry = self._find_field(soup, "Category") or self._find_field(soup, "Industry")
            broker_name = self._find_field(soup, "Broker") or self._find_field(soup, "Listed By")
            year_established = self._parse_int(self._find_field(soup, "Established"))
            employees = self._parse_int(self._find_field(soup, "Employees"))

            # Boolean fields from description/listing
            text_lower = (description + " " + html).lower()
            is_franchise = "franchise" in text_lower and "not a franchise" not in text_lower
            real_estate = "real estate included" in text_lower or "real estate is included" in text_lower
            seller_financing = "seller financing" in text_lower or "owner financing" in text_lower

            return Business(
                source=self.SOURCE_NAME,
                source_url=url,
                title=title,
                asking_price=asking_price,
                revenue=revenue,
                cash_flow=cash_flow,
                ebitda=ebitda,
                industry=industry,
                location_state=state,
                location_city=city,
                description=description,
                broker_name=broker_name,
                broker_email=None,  # Usually not on page
                year_established=year_established,
                employees=employees,
                is_franchise=is_franchise,
                real_estate_included=real_estate,
                seller_financing=seller_financing,
                scraped_at=datetime.utcnow(),
                raw_data={"source_url": url},
            )
        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Failed to parse {url}: {e}")
            return None

    def _find_field(self, soup: BeautifulSoup, label: str) -> Optional[str]:
        """Find a labeled field value in the page."""
        # Try dt/dd pattern
        for dt in soup.find_all("dt"):
            if label.lower() in dt.get_text(strip=True).lower():
                dd = dt.find_next_sibling("dd")
                if dd:
                    return dd.get_text(strip=True)

        # Try label/value spans
        for elem in soup.find_all(string=lambda t: t and label.lower() in t.lower()):
            parent = elem.parent
            if parent:
                sibling = parent.find_next_sibling()
                if sibling:
                    return sibling.get_text(strip=True)
                # Check if value is in the same parent
                text = parent.get_text(strip=True)
                if ":" in text:
                    return text.split(":", 1)[1].strip()

        return None

    @staticmethod
    def _extract_text(soup: BeautifulSoup, selector: str) -> Optional[str]:
        elem = soup.select_one(selector)
        return elem.get_text(strip=True) if elem else None

    @staticmethod
    def _parse_dollar(text: Optional[str]) -> Optional[float]:
        if not text:
            return None
        cleaned = text.replace("$", "").replace(",", "").replace(" ", "").strip()
        try:
            return float(cleaned)
        except ValueError:
            return None

    @staticmethod
    def _parse_int(text: Optional[str]) -> Optional[int]:
        if not text:
            return None
        cleaned = "".join(c for c in text if c.isdigit())
        try:
            return int(cleaned) if cleaned else None
        except ValueError:
            return None

    @staticmethod
    def _parse_location(text: str) -> tuple[Optional[str], Optional[str]]:
        """Parse 'City, ST' or 'City, State' into (city, state_code)."""
        if not text:
            return None, None
        parts = [p.strip() for p in text.split(",")]
        if len(parts) >= 2:
            city = parts[0]
            state = parts[-1].strip().upper()[:2]
            return city, state
        return None, None
