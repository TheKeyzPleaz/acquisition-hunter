"""Transworld Business Advisors scraper.

Listings are loaded via a GraphQL-powered JS widget. We use Playwright
to wait for the content to render, then parse the DOM.
"""

import re
from datetime import datetime
from typing import Optional

from bs4 import BeautifulSoup
from loguru import logger

from src.models import Business
from src.scrapers.base import BaseScraper
from src.scrapers.registry import register_scraper

# Transworld uses /locations/{state}/{region}/buy-a-business/active-business-listings
STATE_PAGES = {
    "TX": "/locations/texas/dallasfortworthcentral/buy-a-business/active-business-listings",
    "NV": "/locations/nevada/lasvegas/buy-a-business/active-business-listings",
    "AZ": "/locations/arizona/phoenix/buy-a-business/active-business-listings",
    "GA": "/locations/georgia/atlanta/buy-a-business/active-business-listings",
    "NC": "/locations/northcarolina/charlotte/buy-a-business/active-business-listings",
    "UT": "/locations/utah/saltlakecity/buy-a-business/active-business-listings",
    "FL": "/locations/florida/southflorida/buy-a-business/active-business-listings",
}


@register_scraper
class TransworldScraper(BaseScraper):
    SOURCE_NAME = "transworld"
    BASE_URL = "https://www.tworld.com"
    TIER = "marketplace"

    def _fetch_with_wait(self, url: str, wait_selector: str = None, wait_ms: int = 10000) -> Optional[str]:
        """Fetch a page and wait for JS content to render."""
        self._start_browser()
        page = None
        try:
            self._random_delay()
            page = self._context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            if wait_selector:
                try:
                    page.wait_for_selector(wait_selector, timeout=20000)
                except Exception:
                    pass
            page.wait_for_timeout(wait_ms)
            html = page.content()
            page.close()
            return html
        except Exception as e:
            logger.warning(f"[{self.SOURCE_NAME}] Error fetching {url}: {e}")
            if page and not page.is_closed():
                page.close()
            return None

    def scrape(self, states=None, min_cash_flow=None, max_pages=5) -> list[Business]:
        states = states or list(STATE_PAGES.keys())
        all_listings: list[Business] = []

        for sc in states:
            path = STATE_PAGES.get(sc.upper())
            if not path:
                continue
            url = f"{self.BASE_URL}{path}"
            logger.info(f"[{self.SOURCE_NAME}] Scraping {sc}: {url}")

            html = self._fetch_with_wait(
                url,
                wait_selector="a[href*='/listing'], .listing-card, .business-card, .card",
            )
            if not html:
                continue

            listing_urls = self._parse_search_results(html)
            logger.info(f"[{self.SOURCE_NAME}] {sc}: {len(listing_urls)} listing URLs found")

            for lu in listing_urls:
                full = lu if lu.startswith("http") else f"{self.BASE_URL}{lu}"
                if self.should_skip(full):
                    continue
                detail = self._fetch_with_wait(full, wait_selector="h1, .listing-title")
                if detail:
                    b = self._parse_listing_page(detail, full)
                    if b:
                        all_listings.append(b)

        self._log_results(all_listings)
        return all_listings

    def _parse_search_results(self, html: str) -> list[str]:
        soup = BeautifulSoup(html, "lxml")
        urls = []
        # Look for any links that look like listing detail pages
        for a in soup.find_all("a", href=True):
            href = a["href"]
            # Transworld listing URLs contain /listings/ or /listing/
            if re.search(r"/listing[s]?/[\w-]+", href) and href not in urls:
                urls.append(href)
        # Also look for links with business-related text
        if not urls:
            for a in soup.find_all("a", href=True):
                href = a["href"]
                text = a.get_text(strip=True)
                # Skip nav/footer links, look for real listing links
                if (href and text and len(text) > 10
                        and "/buy-a-business/" not in href
                        and "/locations/" not in href
                        and href.startswith("/")
                        and not href.startswith("/wp-")
                        and href not in urls):
                    urls.append(href)
        return urls

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        try:
            soup = BeautifulSoup(html, "lxml")

            title_elem = soup.select_one("h1") or soup.select_one("h2")
            title = title_elem.get_text(strip=True) if title_elem else "Unknown"

            desc = soup.select_one(
                ".listing-description, .description, .entry-content, "
                ".business-description, article"
            )
            description = desc.get_text(strip=True) if desc else ""
            if not description:
                paragraphs = soup.select("p")
                description = " ".join(p.get_text(strip=True) for p in paragraphs[:5])

            text = soup.get_text()
            text_lower = text.lower()

            asking_price = self._extract_dollar(text, ["asking price", "price:", "list price"])
            revenue = self._extract_dollar(text, ["revenue:", "gross revenue:", "annual revenue"])
            cash_flow = self._extract_dollar(text, ["cash flow:", "sde:", "net income", "net profit"])
            ebitda = self._extract_dollar(text, ["ebitda:"])

            # Location
            location_state = None
            location_city = None
            loc_text = self._find_field(soup, "Location")
            if loc_text:
                parts = [p.strip() for p in loc_text.split(",")]
                if len(parts) >= 2:
                    location_city = parts[0]
                    location_state = parts[-1].strip().upper()[:2]
            # Fallback: extract from URL
            if not location_state:
                for code, path in STATE_PAGES.items():
                    if path.split("/")[2] in url.lower():
                        location_state = code
                        break

            industry = self._find_field(soup, "Industry") or self._find_field(soup, "Category")
            broker_name = self._find_field(soup, "Broker") or self._find_field(soup, "Advisor") or self._find_field(soup, "Contact")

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
                location_city=location_city,
                description=description,
                broker_name=broker_name,
                is_franchise="franchise" in text_lower and "not a franchise" not in text_lower,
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
        for strong in soup.find_all(["strong", "b", "th"]):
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
