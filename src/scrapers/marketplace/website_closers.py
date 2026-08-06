"""Website Closers scraper — e-commerce, Amazon FBA, SaaS businesses."""

import re
from datetime import datetime
from typing import Optional

from bs4 import BeautifulSoup
from loguru import logger

from src.models import Business
from src.scrapers.base import BaseScraper
from src.scrapers.registry import register_scraper


@register_scraper
class WebsiteClosersScraper(BaseScraper):
    SOURCE_NAME = "website_closers"
    BASE_URL = "https://www.websiteclosers.com"
    TIER = "marketplace"

    def scrape(self, states=None, min_cash_flow=None, max_pages=3) -> list[Business]:
        all_listings: list[Business] = []

        for page_num in range(1, max_pages + 1):
            url = f"{self.BASE_URL}/businesses-for-sale/"
            if page_num > 1:
                url += f"page/{page_num}/"

            html = self._fetch(url)
            if not html:
                break

            listing_urls = self._parse_search_results(html)
            if not listing_urls:
                logger.info(f"[{self.SOURCE_NAME}] No more listings on page {page_num}")
                break

            logger.info(f"[{self.SOURCE_NAME}] Page {page_num}: {len(listing_urls)} listings found")

            for lu in listing_urls:
                full = lu if lu.startswith("http") else f"{self.BASE_URL}{lu}"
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

        # Website Closers uses /businesses/{slug} pattern for listings
        for a in soup.find_all("a", href=True):
            href = a["href"]
            # Match /businesses/{slug} but not /businesses-for-sale/
            if re.match(r"https?://www\.websiteclosers\.com/businesses/[a-z0-9-]+", href):
                if href not in urls:
                    urls.append(href)
            elif re.match(r"/businesses/[a-z0-9-]+", href):
                full = f"{self.BASE_URL}{href}"
                if full not in urls:
                    urls.append(full)

        return urls

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        try:
            soup = BeautifulSoup(html, "lxml")

            # Title from h1
            h1 = soup.find("h1")
            title = h1.get_text(strip=True) if h1 else "Unknown"
            # Clean up long titles - take first part before "|"
            if "|" in title:
                title = title.split("|")[0].strip()

            # Get visible text for financial data extraction
            body_text = soup.get_text(" ", strip=True)

            # Extract financial figures from visible text
            asking_price = self._extract_labeled_value(body_text, ["asking price", "list price", "listing price"])
            revenue = self._extract_labeled_value(body_text, ["revenue", "gross revenue", "annual revenue"])
            cash_flow = self._extract_labeled_value(body_text, ["cash flow", "sde", "net income", "net profit", "discretionary earnings"])

            # Description
            desc = soup.select_one(".entry-content, .listing-description, .description, article")
            description = desc.get_text(strip=True)[:2000] if desc else ""

            # Industry from title or meta
            industry = "E-Commerce"
            title_lower = title.lower()
            if "saas" in title_lower:
                industry = "SaaS"
            elif "amazon" in title_lower or "fba" in title_lower:
                industry = "Amazon FBA"
            elif "agency" in title_lower:
                industry = "Digital Agency"
            elif "ecommerce" in title_lower or "e-commerce" in title_lower:
                industry = "E-Commerce"

            text_lower = (description + " " + html[:5000]).lower()
            seller_financing = "seller financing" in text_lower or "owner financing" in text_lower
            sba = "sba" in text_lower

            return Business(
                source=self.SOURCE_NAME,
                source_url=url,
                title=title,
                asking_price=asking_price,
                revenue=revenue,
                cash_flow=cash_flow,
                industry=industry,
                location_state="Online",
                description=description,
                seller_financing=seller_financing or sba,
                scraped_at=datetime.utcnow(),
                raw_data={"source_url": url},
            )
        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Failed to parse {url}: {e}")
            return None

    def _extract_labeled_value(self, text: str, labels: list[str]) -> Optional[float]:
        """Extract a dollar value that follows any of the given labels."""
        text_lower = text.lower()
        for label in labels:
            idx = text_lower.find(label)
            if idx >= 0:
                # Look for dollar amount within 100 chars after label
                after = text[idx:idx + 100]
                match = re.search(r"\$[\d,]+(?:\.\d+)?", after)
                if match:
                    return self._parse_dollar(match.group())
        return None

    @staticmethod
    def _parse_dollar(text: Optional[str]) -> Optional[float]:
        if not text:
            return None
        match = re.search(r"\$[\d,]+(?:\.\d+)?", text)
        if match:
            cleaned = match.group().replace("$", "").replace(",", "")
            try:
                return float(cleaned)
            except ValueError:
                return None
        return None
