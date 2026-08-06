"""BusinessBroker.net scraper."""

import json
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
    "NV": "nevada",
    "TX": "texas",
    "NC": "north-carolina",
    "AZ": "arizona",
    "UT": "utah",
    "GA": "georgia",
}

# Industry slugs that map to /industry/{slug}-businesses-for-sale.aspx
INDUSTRY_SLUGS = {
    "environmental": "green-recycling-service",
    "cleaning": "cleaning-businesses",
    "utilities": "electric-gas-water-sanitary-utility",
    "construction": "construction-service",
    "healthcare": "health-care-and-fitness",
    "technology": "computer-and-it-service",
    "consulting": "consulting",
    "transportation": "transportation-service",
    "security": "security-surveillance-service",
    "manufacturing": "manufacturing",
    "automotive": "automotive-service-and-part",
    "food": "food-and-beverage-restaurant",
}


@register_scraper
class BusinessBrokerScraper(BaseScraper):
    SOURCE_NAME = "businessbroker"
    BASE_URL = "https://www.businessbroker.net"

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
                    if self.should_skip(full_url):
                        continue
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

    def search_keyword(
        self,
        keywords: list[str],
        states: Optional[list[str]] = None,
        max_pages: int = 3,
    ) -> list[Business]:
        """Search BusinessBroker.net by keyword and/or industry category.

        Uses /keyword/{slug} and /industry/{slug} URL patterns.
        Supports combining with state filters via /keyword/{state}/{slug}.
        """
        all_listings: list[Business] = []
        state_slugs = []
        if states:
            state_slugs = [STATE_SLUGS.get(s.upper(), s.lower()) for s in states]

        for keyword in keywords:
            kw_slug = keyword.lower().replace(" ", "-").replace("_", "-")

            # Try industry slug first if it matches
            industry_slug = INDUSTRY_SLUGS.get(keyword.lower())

            urls_to_try = []

            if industry_slug:
                urls_to_try.append(
                    f"{self.BASE_URL}/industry/{industry_slug}-businesses-for-sale.aspx"
                )

            # Keyword search — with and without state
            if state_slugs:
                for ss in state_slugs:
                    urls_to_try.append(
                        f"{self.BASE_URL}/keyword/{ss}/{kw_slug}-businesses-for-sale.aspx"
                    )
            else:
                urls_to_try.append(
                    f"{self.BASE_URL}/keyword/{kw_slug}-businesses-for-sale.aspx"
                )

            for base_url in urls_to_try:
                for page in range(1, max_pages + 1):
                    page_url = base_url
                    if page > 1:
                        page_url += f"?page={page}"

                    logger.info(f"[{self.SOURCE_NAME}] Keyword search: {page_url}")
                    html = self._fetch(page_url)
                    if not html:
                        break

                    listing_urls = self._parse_search_results(html)
                    if not listing_urls:
                        break

                    for listing_url in listing_urls:
                        full_url = urljoin(self.BASE_URL, listing_url)
                        if self.should_skip(full_url):
                            continue
                        detail_html = self._fetch(full_url)
                        if detail_html:
                            business = self._parse_listing_page(detail_html, full_url)
                            if business:
                                all_listings.append(business)

                    logger.info(
                        f"[{self.SOURCE_NAME}] Keyword '{keyword}' page {page}: "
                        f"{len(listing_urls)} listings"
                    )

        self._log_results(all_listings)
        return all_listings

    def _build_search_url(self, state_slug: str, min_cash_flow: float, page: int) -> str:
        # Correct URL pattern: /state/{state}-businesses-for-sale.aspx
        base = f"{self.BASE_URL}/state/{state_slug}-businesses-for-sale.aspx"
        params = []
        if page > 1:
            params.append(f"page={page}")
        if params:
            base += "?" + "&".join(params)
        return base

    def _parse_search_results(self, html: str) -> list[str]:
        soup = BeautifulSoup(html, "lxml")
        urls = []
        # Listing URLs: /business-for-sale/{slug}/{id}.aspx
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if re.match(r"/business-for-sale/.+/\d+\.aspx", href):
                if href not in urls:
                    urls.append(href)
        return urls

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        try:
            soup = BeautifulSoup(html, "lxml")

            # Parse JSON-LD blocks for structured data (contact info, financials, location)
            org_data, local_biz_data = self._parse_json_ld(soup)

            # Title from H1
            title_elem = soup.select_one("h1, .listing-title, .business-title")
            title = title_elem.get_text(strip=True) if title_elem else "Unknown"

            # Financials: prefer JSON-LD, fallback to HTML
            asking_price = self._parse_dollar(self._find_field(soup, "Asking Price"))
            revenue = self._get_json_ld_offer(org_data, 0) or self._parse_dollar(
                self._find_field(soup, "Revenue") or self._find_field(soup, "Gross Revenue")
            )
            cash_flow = self._get_json_ld_offer(org_data, 1) or self._parse_dollar(
                self._find_field(soup, "Cash Flow") or self._find_field(soup, "SDE")
            )
            ebitda = self._parse_dollar(self._find_field(soup, "EBITDA"))

            # Description: prefer JSON-LD (cleaner), fallback to HTML
            description = org_data.get("description", "") if org_data else ""
            if not description:
                desc_elem = soup.select_one(".listing-description, .business-description, #description, .description")
                description = desc_elem.get_text(strip=True) if desc_elem else ""

            # Location from JSON-LD LocalBusiness block
            city, state = None, None
            if local_biz_data:
                addr = local_biz_data.get("address", {})
                city = addr.get("addressLocality")
                state = addr.get("addressRegion")
                if city and city.lower() == "not disclosed":
                    city = None
            # Fallback to H2 span or HTML field
            if not city or not state:
                h2 = soup.select_one("h2")
                if h2:
                    spans = h2.find_all("span")
                    if spans:
                        loc_text = spans[0].get_text(strip=True)
                        parts = [p.strip() for p in loc_text.split(",")]
                        if len(parts) >= 2:
                            city = city or parts[0]
                            state = state or parts[-1].strip().upper()[:2]
            if not city and not state:
                location_text = self._find_field(soup, "Location") or ""
                city, state = self._parse_location(location_text)

            # Broker contact info from JSON-LD Organization block
            broker_name = None
            broker_email = None
            broker_phone = None
            if org_data:
                founder = org_data.get("founder", {})
                if isinstance(founder, dict):
                    name = founder.get("name", "")
                    if name and name.lower() != "not disclosed":
                        broker_name = name
                email = org_data.get("email", "")
                if email and email.lower() != "not disclosed" and "@" in email:
                    broker_email = email
                phone = org_data.get("telephone", "")
                if phone and phone.lower() != "not disclosed":
                    broker_phone = phone

            # Fallback broker name from contact_seller section or HTML
            if not broker_name:
                contact_li = soup.select("ul.contact_seller_content li")
                for li in contact_li:
                    strong = li.find("strong")
                    if strong and "contact" in strong.get_text(strip=True).lower():
                        name = li.get_text(strip=True).replace(strong.get_text(strip=True), "").strip().lstrip(":\xa0 ")
                        if name and name.lower() != "not disclosed":
                            broker_name = name
                            break
            if not broker_name:
                broker_name = self._find_field(soup, "Broker") or self._find_field(soup, "Listed By")

            # Year established & employees from JSON-LD, fallback to HTML
            year_established = None
            if org_data and org_data.get("foundingDate"):
                year_established = self._parse_int(str(org_data["foundingDate"]))
            if not year_established:
                year_established = self._parse_int(self._find_field(soup, "Established"))

            employees = None
            if org_data:
                emp = org_data.get("numberOfEmployees", {})
                if isinstance(emp, dict):
                    employees = self._parse_int(str(emp.get("value", "")))
            if not employees:
                employees = self._parse_int(self._find_field(soup, "Employees"))

            industry = self._find_field(soup, "Industry") or self._find_field(soup, "Category")

            text_lower = (description + " " + html[:5000]).lower()
            is_franchise = "franchise" in text_lower and "not a franchise" not in text_lower
            real_estate = "real estate included" in text_lower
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
                broker_email=broker_email,
                broker_phone=broker_phone,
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

    def _parse_json_ld(self, soup: BeautifulSoup) -> tuple[Optional[dict], Optional[dict]]:
        """Parse JSON-LD blocks for Organization and LocalBusiness data."""
        org_data = None
        local_biz_data = None
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string)
                if isinstance(data, dict):
                    dtype = data.get("@type", "")
                    if dtype == "Organization":
                        org_data = data
                    elif dtype == "LocalBusiness":
                        local_biz_data = data
            except (json.JSONDecodeError, TypeError):
                continue
        return org_data, local_biz_data

    @staticmethod
    def _get_json_ld_offer(org_data: Optional[dict], index: int) -> Optional[float]:
        """Extract a financial value from JSON-LD makesOffer array."""
        if not org_data:
            return None
        offers = org_data.get("makesOffer", [])
        if index < len(offers):
            price = offers[index].get("price")
            if price:
                try:
                    val = float(str(price).replace(",", ""))
                    return val if val > 0 else None
                except (ValueError, TypeError):
                    return None
        return None

    def _find_field(self, soup: BeautifulSoup, label: str) -> Optional[str]:
        for dt in soup.find_all("dt"):
            if label.lower() in dt.get_text(strip=True).lower():
                dd = dt.find_next_sibling("dd")
                if dd:
                    return dd.get_text(strip=True)

        for elem in soup.find_all(string=lambda t: t and label.lower() in t.lower()):
            parent = elem.parent
            if parent:
                sibling = parent.find_next_sibling()
                if sibling:
                    return sibling.get_text(strip=True)
                text = parent.get_text(strip=True)
                if ":" in text:
                    return text.split(":", 1)[1].strip()
        return None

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
        if not text:
            return None, None
        parts = [p.strip() for p in text.split(",")]
        if len(parts) >= 2:
            return parts[0], parts[-1].strip().upper()[:2]
        return None, None
