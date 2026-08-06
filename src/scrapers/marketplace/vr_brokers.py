"""VR Business Brokers scraper — nationwide franchise brokerage.

Listings are hosted on the main site but detail pages link to regional
sub-domains (e.g. vrmiamicenter.com, vrdallas.com).
"""

import re
from datetime import datetime
from typing import Optional

from bs4 import BeautifulSoup
from loguru import logger

from src.models import Business
from src.scrapers.base import BaseScraper
from src.scrapers.registry import register_scraper


@register_scraper
class VRBrokersScraper(BaseScraper):
    SOURCE_NAME = "vr_brokers"
    BASE_URL = "https://www.vrbusinessbrokers.com"
    TIER = "marketplace"

    def scrape(self, states=None, min_cash_flow=None, max_pages=5) -> list[Business]:
        all_listings: list[Business] = []
        # VR Brokers has a single listings page, not state-based search
        for page in range(1, max_pages + 1):
            url = f"{self.BASE_URL}/businesses-for-sale/"
            if page > 1:
                url += f"?wpv_paged={page}"
            logger.info(f"[{self.SOURCE_NAME}] Scraping page {page}...")
            html = self._fetch(url)
            if not html:
                break
            listing_urls = self._parse_search_results(html)
            if not listing_urls:
                logger.info(f"[{self.SOURCE_NAME}] No listings on page {page}")
                break
            logger.info(f"[{self.SOURCE_NAME}] Page {page}: {len(listing_urls)} listings")
            for lu in listing_urls:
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
        # Listing cards link to regional sub-domains: vr*.com/listing/...
        for a in soup.find_all("a", href=True):
            href = a["href"]
            # Match both internal and external listing URLs
            if "/listing/" in href and href.startswith("http"):
                if href not in urls:
                    urls.append(href)
            elif "/listing/" in href:
                full = f"{self.BASE_URL}{href}" if href.startswith("/") else href
                if full not in urls:
                    urls.append(full)
        # Also check for card-style links with image holders
        for card in soup.select(".image-holder a, .ftrdimg a, a[href*='listing']"):
            href = card.get("href", "")
            if href and "/listing/" in href and href not in urls:
                if href.startswith("http"):
                    urls.append(href)
        return urls

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        try:
            soup = BeautifulSoup(html, "lxml")

            title_elem = soup.select_one("h1") or soup.select_one("h2")
            title = title_elem.get_text(strip=True) if title_elem else "Unknown"

            # Description
            desc = soup.select_one(
                ".listing-description, .description, .entry-content, "
                ".wpb_text_column, article .content, .elementor-text-editor"
            )
            description = desc.get_text(strip=True) if desc else ""
            if not description:
                # Try paragraphs in main content
                paragraphs = soup.select("article p, .content p, .entry-content p")
                description = " ".join(p.get_text(strip=True) for p in paragraphs[:5])

            text = soup.get_text()
            text_lower = text.lower()

            # Financial data
            asking_price = self._extract_dollar(text, ["asking price", "price:", "list price"])
            revenue = self._extract_dollar(text, ["revenue:", "gross revenue:", "annual revenue"])
            cash_flow = self._extract_dollar(text, ["cash flow:", "sde:", "net income:", "net profit"])
            ebitda = self._extract_dollar(text, ["ebitda:"])

            # Location from text
            location_state = None
            location_city = None
            state_names = {
                "TX": "texas", "NV": "nevada", "NC": "north carolina",
                "AZ": "arizona", "UT": "utah", "GA": "georgia",
                "FL": "florida", "CA": "california", "CO": "colorado",
                "OH": "ohio", "PA": "pennsylvania", "NY": "new york",
                "IL": "illinois", "MI": "michigan", "MN": "minnesota",
            }
            for code, name in state_names.items():
                if name in text_lower or f", {code}" in text.upper():
                    location_state = code
                    break

            # Try to get location from URL (regional sub-domains often indicate area)
            if not location_state:
                url_lower = url.lower()
                region_map = {
                    "miami": "FL", "dallas": "TX", "sanantonio": "TX",
                    "charlotte": "NC", "twincities": "MN", "bocaraton": "FL",
                    "atlanta": "GA", "phoenix": "AZ", "lasvegas": "NV",
                }
                for region, state in region_map.items():
                    if region in url_lower:
                        location_state = state
                        break

            # Broker / industry
            industry = self._find_field(soup, "Industry") or self._find_field(soup, "Category")
            broker_name = self._find_field(soup, "Broker") or self._find_field(soup, "Listed By") or self._find_field(soup, "Contact")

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
                parent = strong.parent
                if parent:
                    td = parent.find_next_sibling("td")
                    if td:
                        return td.get_text(strip=True)
        return None

    @staticmethod
    def _pd(t):
        if not t:
            return None
        try:
            return float(t.replace("$", "").replace(",", "").strip())
        except ValueError:
            return None
