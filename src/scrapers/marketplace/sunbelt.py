"""Sunbelt Business Brokers scraper — largest brokerage network."""

import re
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
class SunbeltScraper(BaseScraper):
    SOURCE_NAME = "sunbelt"
    BASE_URL = "https://www.sunbeltnetwork.com"
    TIER = "marketplace"
    USE_PROXY = True  # Cloudflare WAF — needs residential proxy

    def scrape(self, states=None, min_cash_flow=None, max_pages=5) -> list[Business]:
        states = states or list(STATE_SLUGS.keys())
        all_listings: list[Business] = []
        for sc in states:
            slug = STATE_SLUGS.get(sc.upper())
            if not slug:
                continue
            logger.info(f"[{self.SOURCE_NAME}] Scraping {sc}...")
            for page in range(1, max_pages + 1):
                # Correct URL: /business-search/business-results/state-{state}/
                url = f"{self.BASE_URL}/business-search/business-results/state-{slug}/"
                if page > 1:
                    url += f"?page={page}"
                html = self._fetch(url)
                if not html:
                    break
                listing_urls = self._parse_search_results(html)
                if not listing_urls:
                    logger.info(f"[{self.SOURCE_NAME}] No listings on page {page} for {sc}")
                    break
                logger.info(f"[{self.SOURCE_NAME}] {sc} page {page}: {len(listing_urls)} listings")
                for lu in listing_urls:
                    full = urljoin(self.BASE_URL, lu)
                    if self.should_skip(full):
                        continue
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
        for a in soup.find_all("a", href=True):
            href = a["href"]
            # Match listing detail URLs
            if re.search(r"/business-search/[\w-]+-for-sale/|/listing/|/business/\d+", href):
                if href not in urls:
                    urls.append(href)
        # Fallback: look for links with financial text nearby
        if not urls:
            for a in soup.select("a.listing-link, .listing a, h3 a, h2 a, .card a"):
                href = a.get("href", "")
                if href and href not in urls and not href.startswith("#"):
                    urls.append(href)
        return urls

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        try:
            soup = BeautifulSoup(html, "lxml")

            title_elem = soup.select_one("h1") or soup.select_one("h2")
            title = title_elem.get_text(strip=True) if title_elem else "Unknown"

            desc = soup.select_one(".listing-description, .description, .entry-content, article")
            description = desc.get_text(strip=True) if desc else ""

            text = soup.get_text()
            text_lower = text.lower()

            asking_price = self._extract_dollar(text, ["asking price", "price:", "list price"])
            revenue = self._extract_dollar(text, ["revenue:", "gross revenue:", "annual revenue"])
            cash_flow = self._extract_dollar(text, ["cash flow:", "sde:", "discretionary earnings"])
            ebitda = self._extract_dollar(text, ["ebitda:"])

            industry = self._find_field(soup, "Industry") or self._find_field(soup, "Category")
            broker_name = self._find_field(soup, "Broker") or self._find_field(soup, "Listed By")

            # Location
            location_state = None
            location_city = None
            loc_text = self._find_field(soup, "Location")
            if loc_text:
                parts = [p.strip() for p in loc_text.split(",")]
                if len(parts) >= 2:
                    location_city = parts[0]
                    location_state = parts[-1].strip().upper()[:2]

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
        return None

    @staticmethod
    def _pd(t):
        if not t:
            return None
        try:
            return float(t.replace("$", "").replace(",", "").strip())
        except ValueError:
            return None
