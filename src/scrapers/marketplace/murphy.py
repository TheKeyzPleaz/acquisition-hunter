"""Murphy Business Sales scraper — strong in Southeast."""

import re
from datetime import datetime
from typing import Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from loguru import logger

from src.models import Business
from src.scrapers.base import BaseScraper
from src.scrapers.registry import register_scraper


@register_scraper
class MurphyScraper(BaseScraper):
    SOURCE_NAME = "murphy"
    BASE_URL = "https://murphybusiness.com"
    TIER = "marketplace"

    def scrape(self, states=None, min_cash_flow=None, max_pages=5) -> list[Business]:
        all_listings: list[Business] = []
        # Murphy uses a single listing page, not state-based search
        url = f"{self.BASE_URL}/business-brokerage/view-our-listings/"
        logger.info(f"[{self.SOURCE_NAME}] Scraping listings page...")
        html = self._fetch(url)
        if not html:
            self._log_results(all_listings)
            return all_listings

        listing_urls = self._parse_search_results(html)
        logger.info(f"[{self.SOURCE_NAME}] Found {len(listing_urls)} listing URLs")

        for lu in listing_urls[:max_pages * 10]:  # Limit total listings
            if self.should_skip(lu):
                continue
            detail = self._fetch(lu)
            if detail:
                b = self._parse_listing_page(detail, lu)
                if b:
                    all_listings.append(b)

        self._log_results(all_listings)
        return all_listings

    def _parse_search_results(self, html: str) -> list[str]:
        soup = BeautifulSoup(html, "lxml")
        urls = []
        # Murphy listing URLs: /business-brokerage/detail/{id}/{slug}
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if re.search(r"/business-brokerage/detail/\d+/", href):
                full = href if href.startswith("http") else f"{self.BASE_URL}{href}"
                if full not in urls:
                    urls.append(full)
        return urls

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        try:
            soup = BeautifulSoup(html, "lxml")
            title = soup.select_one("h1")
            title = title.get_text(strip=True) if title else "Unknown"

            desc = soup.select_one(".listing-description, .description, .entry-content, article")
            description = desc.get_text(strip=True) if desc else ""

            text = soup.get_text()
            text_lower = text.lower()

            asking_price = self._extract_dollar(text, ["asking price", "price:"])
            revenue = self._extract_dollar(text, ["revenue:", "gross revenue:"])
            cash_flow = self._extract_dollar(text, ["cash flow:", "sde:", "seller's discretionary"])
            ebitda = self._extract_dollar(text, ["ebitda:"])

            # Try to extract location from URL slug or text
            location_state = None
            for state_code in ["TX", "NV", "NC", "AZ", "UT", "GA", "FL", "CA"]:
                state_names = {
                    "TX": "texas", "NV": "nevada", "NC": "north carolina",
                    "AZ": "arizona", "UT": "utah", "GA": "georgia",
                    "FL": "florida", "CA": "california",
                }
                if state_names.get(state_code, "").lower() in text_lower or f", {state_code}" in text.upper():
                    location_state = state_code
                    break

            broker_name = self._find_field(soup, "Broker") or self._find_field(soup, "Agent")
            industry = self._find_field(soup, "Industry") or self._find_field(soup, "Category")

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
                seller_financing="seller financing" in text_lower,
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
        for dt in soup.find_all("dt"):
            if label.lower() in dt.get_text(strip=True).lower():
                dd = dt.find_next_sibling("dd")
                if dd:
                    return dd.get_text(strip=True)
        for elem in soup.find_all(string=lambda t: t and label.lower() in t.lower()):
            parent = elem.parent
            if parent and parent.name != "script":
                sibling = parent.find_next_sibling()
                if sibling and sibling.name != "script":
                    text = sibling.get_text(strip=True)
                    # Skip JSON/garbage data
                    if text and not text.startswith("{") and len(text) < 200:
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
