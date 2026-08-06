"""Flippa.com scraper (Playwright-based)."""

import re
from datetime import datetime
from typing import Optional

from bs4 import BeautifulSoup
from loguru import logger

from src.models import Business
from src.scrapers.base import BaseScraper
from src.scrapers.registry import register_scraper


@register_scraper
class FlippaScraper(BaseScraper):
    SOURCE_NAME = "flippa"
    BASE_URL = "https://flippa.com"
    TIER = "marketplace"

    def scrape(self, states=None, min_cash_flow=None, max_pages=3) -> list[Business]:
        all_listings: list[Business] = []

        for page_num in range(1, max_pages + 1):
            url = (
                f"{self.BASE_URL}/search?"
                f"filter%5Bproperty_type%5D=established_website,saas,ecommerce"
                f"&filter%5Bstatus%5D=open"
                f"&page={page_num}"
            )

            html = self._fetch(url)
            if not html:
                break

            listings = self._parse_search_results(html)
            if not listings:
                logger.info(f"[{self.SOURCE_NAME}] No more listings on page {page_num}")
                break

            logger.info(f"[{self.SOURCE_NAME}] Page {page_num}: {len(listings)} listing URLs found")

            # Parse listing data directly from search results (Flippa shows details inline)
            soup = BeautifulSoup(html, "lxml")
            businesses = self._parse_search_cards(soup)
            all_listings.extend(businesses)

        self._log_results(all_listings)
        return all_listings

    def _parse_search_results(self, html: str) -> list[str]:
        soup = BeautifulSoup(html, "lxml")
        urls = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            # Match listing URLs like /item/123456 or full URLs
            if re.search(r"/(?:item|listing)/\d+", href) and href not in urls:
                urls.append(href)
        return urls

    def _parse_search_cards(self, soup: BeautifulSoup) -> list[Business]:
        """Parse business data directly from search result cards."""
        businesses = []

        # Find all elements with dollar amounts that look like listing cards
        for card in soup.select("[class*=listing], [class*=Listing], article, .search-result"):
            try:
                # Find listing link
                link = card.find("a", href=True)
                if not link:
                    continue
                href = link["href"]
                if not re.search(r"/(?:item|listing)/\d+", href):
                    continue

                url = href if href.startswith("http") else f"{self.BASE_URL}{href}"

                # Title
                title_el = card.find(["h2", "h3", "h4"]) or link
                title = title_el.get_text(strip=True) if title_el else "Unknown"

                # Extract financial info from card text
                card_text = card.get_text(" ", strip=True)
                asking_price = self._extract_amount(card_text, ["price", "asking"])
                revenue = self._extract_amount(card_text, ["revenue", "monthly revenue"])
                profit = self._extract_amount(card_text, ["profit", "net profit", "cash flow"])

                if title and title != "Unknown":
                    businesses.append(Business(
                        source=self.SOURCE_NAME,
                        source_url=url,
                        title=title,
                        asking_price=asking_price,
                        revenue=revenue,
                        cash_flow=profit,
                        industry="Online",
                        description=card_text[:500],
                        location_state="Online",
                        scraped_at=datetime.utcnow(),
                        raw_data={"source_url": url},
                    ))
            except Exception as e:
                logger.debug(f"[{self.SOURCE_NAME}] Card parse error: {e}")
                continue

        return businesses

    def _extract_amount(self, text: str, labels: list[str]) -> Optional[float]:
        """Extract a dollar amount near a label in text."""
        text_lower = text.lower()
        for label in labels:
            idx = text_lower.find(label.lower())
            if idx >= 0:
                # Look for dollar amount within 50 chars after the label
                snippet = text[idx:idx + 80]
                match = re.search(r"\$[\d,]+(?:\.\d+)?", snippet)
                if match:
                    return self._parse_dollar(match.group())
        return None

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        return None

    @staticmethod
    def _parse_dollar(text: Optional[str]) -> Optional[float]:
        if not text:
            return None
        cleaned = text.replace("$", "").replace(",", "").strip()
        try:
            return float(cleaned)
        except ValueError:
            return None
