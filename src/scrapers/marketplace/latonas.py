"""Latonas.com scraper — online businesses (SaaS, marketplaces, content)."""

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
class LatonasScraper(BaseScraper):
    SOURCE_NAME = "latonas"
    BASE_URL = "https://latonas.com"
    TIER = "marketplace"

    def scrape(self, states=None, min_cash_flow=None, max_pages=5) -> list[Business]:
        all_listings: list[Business] = []
        for page in range(1, max_pages + 1):
            url = f"{self.BASE_URL}/listings/?page={page}&result_sorting_quantity=50"
            logger.info(f"[{self.SOURCE_NAME}] Scraping page {page}...")
            html = self._fetch(url)
            if not html:
                break
            listing_urls = self._parse_search_results(html)
            if not listing_urls:
                logger.info(f"[{self.SOURCE_NAME}] No listings found on page {page}")
                break
            logger.info(f"[{self.SOURCE_NAME}] Page {page}: {len(listing_urls)} listings found")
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
        # Latonas listing URLs: /listings/{slug}-{id}/
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if re.match(r"/listings/[\w-]+-\d+/?$", href):
                if href not in urls:
                    urls.append(href)
        return urls

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        try:
            soup = BeautifulSoup(html, "lxml")

            # Title is in h2 inside .listing-title-header
            title_elem = soup.select_one(".listing-title-header h2") or soup.select_one("h2") or soup.select_one("h1")
            title = title_elem.get_text(strip=True) if title_elem else "Unknown"

            # Financial data: .numbers divs followed by label text
            asking_price = None
            revenue = None
            cash_flow = None

            # Look for numbers with associated labels
            for num_div in soup.select(".numbers"):
                val_text = num_div.get_text(strip=True)
                # Get the parent and check nearby text for labels
                parent = num_div.parent
                if parent:
                    full_text = parent.get_text(strip=True).lower()
                    parsed = self._pd(val_text)
                    if parsed:
                        if "asking price" in full_text or "list price" in full_text:
                            asking_price = parsed
                        elif "annual revenue" in full_text or "revenue" in full_text:
                            revenue = parsed
                        elif "annual profit" in full_text or "net profit" in full_text or "profit" in full_text:
                            cash_flow = parsed

            # Fallback: try extracting from text patterns
            text = soup.get_text()
            if not asking_price:
                asking_price = self._extract_dollar(text, ["asking price", "list price"])
            if not revenue:
                revenue = self._extract_dollar(text, ["annual revenue", "revenue"])
            if not cash_flow:
                cash_flow = self._extract_dollar(text, ["annual profit", "net profit", "profit"])

            # Description: executive summary or general description
            desc = soup.select_one(".executive-summary, .listing-description, .description")
            description = desc.get_text(strip=True) if desc else ""
            if not description:
                # Try to get text from the main content area
                content = soup.select_one(".listing-content, .content, article")
                description = content.get_text(strip=True)[:2000] if content else ""

            # Category / type
            industry = None
            for label in ["revenue source", "category", "type", "industry"]:
                found = self._find_text_field(soup, label)
                if found:
                    industry = found
                    break

            # Year established
            year_established = None
            est_text = self._find_text_field(soup, "establishment date") or self._find_text_field(soup, "established")
            if est_text:
                year_match = re.search(r"(\d{4})", est_text)
                if year_match:
                    year_established = int(year_match.group(1))

            # Broker info
            broker_name = self._find_text_field(soup, "assigned to") or self._find_text_field(soup, "broker")

            text_lower = text.lower()

            return Business(
                source=self.SOURCE_NAME,
                source_url=url,
                title=title,
                asking_price=asking_price,
                revenue=revenue,
                cash_flow=cash_flow,
                industry=industry,
                description=description,
                broker_name=broker_name,
                year_established=year_established,
                seller_financing="seller financing" in text_lower,
                scraped_at=datetime.utcnow(),
                raw_data={"source_url": url},
            )
        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Failed to parse {url}: {e}")
            return None

    def _find_text_field(self, soup, label):
        """Find a field value by its label text."""
        label_lower = label.lower()
        # Try dt/dd pairs
        for dt in soup.find_all("dt"):
            if label_lower in dt.get_text(strip=True).lower():
                dd = dt.find_next_sibling("dd")
                if dd:
                    return dd.get_text(strip=True)
        # Try bold/strong labels
        for strong in soup.find_all(["strong", "b"]):
            if label_lower in strong.get_text(strip=True).lower():
                parent = strong.parent
                if parent:
                    text = parent.get_text(strip=True)
                    # Remove the label part
                    cleaned = re.sub(r"^.*?:\s*", "", text)
                    if cleaned and cleaned != text:
                        return cleaned
        # Try any text containing the label
        for elem in soup.find_all(string=lambda t: t and label_lower in t.lower()):
            parent = elem.parent
            if parent and parent.name not in ("script", "style"):
                sib = parent.find_next_sibling()
                if sib and sib.name not in ("script", "style"):
                    text = sib.get_text(strip=True)
                    if text and len(text) < 200:
                        return text
        return None

    def _extract_dollar(self, text: str, labels: list[str]) -> Optional[float]:
        text_lower = text.lower()
        for label in labels:
            idx = text_lower.find(label)
            if idx >= 0:
                after = text[idx:idx + 100]
                match = re.search(r"\$?[\d,]+(?:\.\d+)?", after)
                if match:
                    return self._pd(match.group())
        return None

    @staticmethod
    def _pd(text):
        if not text:
            return None
        try:
            cleaned = text.replace("$", "").replace(",", "").strip()
            val = float(cleaned)
            return val if val > 0 else None
        except ValueError:
            return None
