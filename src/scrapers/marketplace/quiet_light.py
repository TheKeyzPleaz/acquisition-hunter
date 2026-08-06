"""Quiet Light Brokerage scraper — premium online businesses."""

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
class QuietLightScraper(BaseScraper):
    SOURCE_NAME = "quiet_light"
    BASE_URL = "https://quietlight.com"
    TIER = "marketplace"

    def scrape(self, states=None, min_cash_flow=None, max_pages=3) -> list[Business]:
        all_listings: list[Business] = []
        min_cf = min_cash_flow or 150_000

        for page_num in range(1, max_pages + 1):
            url = f"{self.BASE_URL}/listings/"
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
                full = lu if lu.startswith("http") else urljoin(self.BASE_URL, lu)
                if self.should_skip(full):
                    continue
                detail = self._fetch(full)
                if detail:
                    b = self._parse_listing_page(detail, full)
                    if b:
                        # Filter by min cash flow
                        if b.cash_flow and b.cash_flow >= min_cf:
                            all_listings.append(b)
                        elif not b.cash_flow:
                            # Include listings without cash flow data for scoring
                            all_listings.append(b)

        self._log_results(all_listings)
        return all_listings

    def _parse_search_results(self, html: str) -> list[str]:
        soup = BeautifulSoup(html, "lxml")
        urls = []

        # Quiet Light uses listing-card links with /listings/{id}/ pattern
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if re.match(r"https?://quietlight\.com/listings/\d+/?", href):
                if href not in urls:
                    urls.append(href)

        # Fallback: any link matching /listings/digits/
        if not urls:
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if re.match(r"/listings/\d+/?", href) and href not in urls:
                    urls.append(href)

        return urls

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        try:
            soup = BeautifulSoup(html, "lxml")

            # Title: h1 shows broker name, so use <title> tag instead
            # Format: "Business Name | Details | ... | Quiet Light"
            title_tag = soup.find("title")
            if title_tag:
                title_text = title_tag.get_text(strip=True)
                # Remove "| Quiet Light" suffix and take the first segment
                parts = [p.strip() for p in title_text.split("|")]
                # Filter out "Quiet Light" from the end
                parts = [p for p in parts if "quiet light" not in p.lower()]
                title = parts[0] if parts else "Unknown"
            else:
                title = "Unknown"

            # Financial data from .inform_rev_text divs
            # Parse asking price BEFORE revenue to avoid mixing them up
            asking_price = self._extract_price(soup)
            revenue = self._extract_labeled_value(soup, "REVENUE")
            income = self._extract_labeled_value(soup, "INCOME")

            # Description
            desc = soup.select_one(".listing-description, .business-description, .entry-content, .description")
            description = desc.get_text(strip=True) if desc else ""

            # Try to extract industry from breadcrumbs or tags
            industry = None
            for el in soup.select(".listing-card__type, .category, .niche, .tag"):
                industry = el.get_text(strip=True)
                if industry:
                    break

            text_lower = (description + " " + html[:5000]).lower()
            seller_financing = "seller financing" in text_lower or "owner financing" in text_lower

            return Business(
                source=self.SOURCE_NAME,
                source_url=url,
                title=title,
                asking_price=asking_price,
                revenue=revenue,
                cash_flow=income,  # "Income" on Quiet Light = SDE/cash flow
                industry=industry,
                description=description,
                seller_financing=seller_financing,
                scraped_at=datetime.utcnow(),
                raw_data={"source_url": url},
            )
        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Failed to parse {url}: {e}")
            return None

    def _extract_price(self, soup: BeautifulSoup) -> Optional[float]:
        """Extract asking price from the listing page."""
        # Look for "Asking Price:" label specifically
        for el in soup.find_all(string=lambda t: t and "asking price" in t.lower()):
            parent = el.parent
            if not parent:
                continue
            text = parent.get_text(strip=True)

            # Skip "Not Disclosed" prices
            if "not disclosed" in text.lower() or "n/a" in text.lower():
                return None

            # Extract the dollar amount that appears after "Asking Price"
            idx = text.lower().find("asking price")
            if idx >= 0:
                after_label = text[idx:]
                match = re.search(r"\$[\d,]+(?:\.\d+)?", after_label)
                if match:
                    return self._parse_dollar(match.group())

        return None

    def _extract_labeled_value(self, soup: BeautifulSoup, label: str) -> Optional[float]:
        """Extract a dollar value that follows a label like REVENUE or INCOME."""
        # Look in .inform_rev_text divs
        for el in soup.select(".inform_rev_text"):
            text = el.get_text(strip=True)
            if label.upper() in text.upper() and "$" in text:
                return self._parse_dollar(text)

        # Fallback: look for label followed by dollar amount anywhere
        for el in soup.find_all(string=lambda t: t and label.upper() in t.upper()):
            parent = el.parent
            if parent:
                # Check next sibling for the value
                for sib in parent.find_next_siblings():
                    text = sib.get_text(strip=True)
                    if "$" in text:
                        return self._parse_dollar(text)
                # Check within parent
                parent_text = parent.get_text(strip=True)
                if "$" in parent_text:
                    return self._parse_dollar(parent_text)

        return None

    @staticmethod
    def _parse_dollar(text: Optional[str]) -> Optional[float]:
        if not text:
            return None
        # Extract the first dollar amount from text
        match = re.search(r"\$[\d,]+(?:\.\d+)?", text)
        if match:
            cleaned = match.group().replace("$", "").replace(",", "")
            try:
                return float(cleaned)
            except ValueError:
                return None
        return None
