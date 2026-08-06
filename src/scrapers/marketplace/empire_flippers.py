"""Empire Flippers marketplace scraper."""

import re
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

    def scrape(self, states=None, min_cash_flow=None, max_pages=3) -> list[Business]:
        all_listings: list[Business] = []

        for page_num in range(1, max_pages + 1):
            url = f"{self.BASE_URL}/marketplace/"
            if page_num > 1:
                url += f"?page={page_num}"

            html = self._fetch(url)
            if not html:
                break

            listing_urls = self._parse_search_results(html)
            if not listing_urls:
                logger.info(f"[{self.SOURCE_NAME}] No more listings on page {page_num}")
                break

            logger.info(f"[{self.SOURCE_NAME}] Page {page_num}: {len(listing_urls)} listings found")

            for lu in listing_urls:
                full_url = lu if lu.startswith("http") else f"{self.BASE_URL}{lu}"
                if self.should_skip(full_url):
                    continue
                detail = self._fetch(full_url)
                if detail:
                    b = self._parse_listing_page(detail, full_url)
                    if b:
                        all_listings.append(b)

        self._log_results(all_listings)
        return all_listings

    def _parse_search_results(self, html: str) -> list[str]:
        soup = BeautifulSoup(html, "lxml")
        urls = []

        # Empire Flippers uses .listing-item containers with /listing/{id} links
        for a in soup.find_all("a", href=True):
            href = a["href"].rstrip("/")  # Normalize trailing slash
            if re.match(r"/listing/\d+$", href) and href not in urls:
                urls.append(href)

        return urls

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        try:
            soup = BeautifulSoup(html, "lxml")

            # Title: use page <title> tag — format "Listing #XXXXX | Empire Flippers"
            # Also extract niche from the page content for a better title
            title_tag = soup.find("title")
            listing_id = ""
            if title_tag:
                title_text = title_tag.get_text(strip=True)
                listing_id = title_text.split("|")[0].strip()

            # Get niche/category for a more descriptive title
            niche = None
            for el in soup.select(".listing-details"):
                text = el.get_text(" ", strip=True)
                # Look for niche info (non-financial text)
                for segment in text.split():
                    if segment and "$" not in segment and segment not in ("New", "Listing", "View", "Unlock"):
                        niche = segment
                        break

            # Build descriptive title
            title = listing_id or "Unknown"

            # Listing Price from .info-price div
            asking_price = self._extract_class_value(soup, "info-price", "Listing Price")

            # Monthly profit from .monthly-profit div -> annualize
            monthly_profit = self._extract_class_value(soup, "monthly-profit", "Profit")
            annual_profit = monthly_profit * 12 if monthly_profit else None

            # Monthly revenue from .monthly-revenue div -> annualize
            monthly_revenue = self._extract_class_value(soup, "monthly-revenue", "Revenue")
            annual_revenue = monthly_revenue * 12 if monthly_revenue else None

            # Description
            desc = soup.select_one(".listing-description, .description, .entry-content")
            description = desc.get_text(strip=True) if desc else ""

            # Industry from niche/monetization
            industry = None
            for el in soup.find_all(string=lambda t: t and "monetization" in t.lower()):
                parent = el.parent
                if parent:
                    sib = parent.find_next_sibling()
                    if sib:
                        industry = sib.get_text(strip=True)
                        break

            return Business(
                source=self.SOURCE_NAME,
                source_url=url,
                title=title,
                asking_price=asking_price,
                revenue=annual_revenue,
                cash_flow=annual_profit,
                industry=industry or niche,
                description=description,
                location_state="Online",
                seller_financing=False,
                scraped_at=datetime.utcnow(),
                raw_data={"source_url": url, "monthly_profit": monthly_profit, "monthly_revenue": monthly_revenue},
            )
        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Failed to parse {url}: {e}")
            return None

    def _extract_class_value(self, soup: BeautifulSoup, class_name: str, label: str) -> Optional[float]:
        """Extract dollar value from a div with the given class."""
        el = soup.select_one(f".{class_name}")
        if el:
            text = el.get_text(strip=True)
            return self._parse_dollar(text)

        # Fallback: search by label text
        for el in soup.find_all(string=lambda t: t and label.lower() in t.lower()):
            parent = el.parent
            if parent:
                text = parent.get_text(strip=True)
                if "$" in text:
                    return self._parse_dollar(text)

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
