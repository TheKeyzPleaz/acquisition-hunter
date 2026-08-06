"""D&B Hoovers / D&B Direct+ API enrichment.

Provides company data enrichment: revenue, employees, SIC codes, year founded,
contact info. Uses D&B Direct+ API (the programmatic backend for D&B Hoovers).

API Docs: https://directplus.documentation.dnb.com/
Auth: OAuth2 client_credentials flow using API key + secret.
"""

import time
from datetime import datetime
from typing import Optional

from loguru import logger

from src.config import get_settings
from src.models import Business
from src.scrapers.base import APIBaseScraper
from src.scrapers.registry import register_scraper


@register_scraper
class DNBHooversEnricher(APIBaseScraper):
    SOURCE_NAME = "dnb_hoovers"
    BASE_URL = "https://plus.dnb.com/v1"
    TIER = "enrichment"

    def __init__(self, delay_seconds: float = 1.0, **kwargs):
        super().__init__(delay_seconds=delay_seconds, **kwargs)
        settings = get_settings()
        self.api_key = settings.dnb_api_key or ""
        self.api_secret = settings.dnb_api_secret or ""
        self._access_token: Optional[str] = None
        self._token_expiry: float = 0

    def _authenticate(self) -> Optional[str]:
        """Get OAuth2 access token from D&B Direct+ API."""
        if self._access_token and time.time() < self._token_expiry:
            return self._access_token

        if not self.api_key or not self.api_secret:
            logger.warning(f"[{self.SOURCE_NAME}] No API credentials set (DNB_API_KEY, DNB_API_SECRET)")
            return None

        import httpx

        try:
            resp = httpx.post(
                "https://plus.dnb.com/v2/token",
                headers={"Content-Type": "application/json"},
                json={"grant_type": "client_credentials"},
                auth=(self.api_key, self.api_secret),
                timeout=30,
            )
            resp.raise_for_status()
            data = resp.json()
            self._access_token = data.get("access_token")
            # Token typically valid for 24 hours, refresh after 23
            self._token_expiry = time.time() + 82800
            return self._access_token
        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Auth failed: {e}")
            return None

    def enrich(self, business: Business) -> Business:
        """Enrich a Business object with D&B company data.

        Uses the D&B Direct+ Search endpoint to find the company,
        then pulls detailed data from the company profile.
        """
        token = self._authenticate()
        if not token:
            return business

        # Step 1: Search for the company
        duns = self._search_company(business, token)
        if not duns:
            return business

        # Step 2: Get company profile
        profile = self._get_company_profile(duns, token)
        if not profile:
            return business

        # Step 3: Apply enrichment data
        org = profile.get("organization", {})

        if business.revenue is None:
            financials = org.get("financials", [{}])
            if financials:
                rev = financials[0].get("yearlyRevenue", [{}])
                if rev:
                    amount = rev[0].get("value")
                    if amount:
                        try:
                            business.revenue = float(amount)
                        except (ValueError, TypeError):
                            pass

        if business.employees is None:
            emp_count = org.get("numberOfEmployees", [{}])
            if emp_count:
                val = emp_count[0].get("value")
                if val:
                    try:
                        business.employees = int(val)
                    except (ValueError, TypeError):
                        pass

        if business.industry is None:
            activities = org.get("industryCodes", [])
            for act in activities:
                if act.get("typeDnBCode") == "3599":  # SIC code
                    business.industry = act.get("description")
                    break
            if not business.industry:
                primary = org.get("primaryIndustryCode", {})
                business.industry = primary.get("description")

        if business.year_established is None:
            started = org.get("startedDate")
            if started and len(started) >= 4:
                try:
                    business.year_established = int(started[:4])
                except ValueError:
                    pass

        if business.location_state is None:
            addr = org.get("primaryAddress", {})
            business.location_state = addr.get("addressRegion", {}).get("abbreviatedName")

        if business.location_city is None:
            addr = org.get("primaryAddress", {})
            business.location_city = addr.get("addressLocality", {}).get("name")

        logger.info(f"[{self.SOURCE_NAME}] Enriched: {business.title} (DUNS: {duns})")
        return business

    def _search_company(self, business: Business, token: str) -> Optional[str]:
        """Search for a company and return its DUNS number."""
        import httpx

        search_name = business.title
        # Clean up common listing title noise
        for noise in ["for sale", "business for sale", "listing", "opportunity"]:
            search_name = search_name.lower().replace(noise, "").strip()

        params = {"searchTerm": search_name}
        if business.location_state:
            params["addressRegion"] = business.location_state

        try:
            time.sleep(self.delay_seconds)
            resp = httpx.get(
                f"{self.BASE_URL}/search/companyList",
                params=params,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json",
                },
                timeout=30,
            )
            resp.raise_for_status()
            data = resp.json()

            results = data.get("searchCandidates", [])
            if results:
                org = results[0].get("organization", {})
                return org.get("duns")

        except Exception as e:
            logger.debug(f"[{self.SOURCE_NAME}] Search failed for '{search_name}': {e}")

        return None

    def _get_company_profile(self, duns: str, token: str) -> Optional[dict]:
        """Get detailed company profile by DUNS number."""
        import httpx

        try:
            time.sleep(self.delay_seconds)
            resp = httpx.get(
                f"{self.BASE_URL}/data/duns/{duns}",
                params={
                    "productId": "cmptcs",  # Comprehensive profile
                    "versionId": "v1",
                },
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json",
                },
                timeout=30,
            )
            resp.raise_for_status()
            return resp.json()

        except Exception as e:
            logger.debug(f"[{self.SOURCE_NAME}] Profile fetch failed for DUNS {duns}: {e}")

        return None

    def scrape(self, states=None, min_cash_flow=None, max_pages=5) -> list[Business]:
        """D&B Hoovers can also be used as a prospecting source.

        Searches for companies in target states matching revenue criteria.
        """
        if not self._authenticate():
            return []

        import httpx

        settings = get_settings()
        states = states or settings.target_states
        all_businesses: list[Business] = []

        for state in states:
            try:
                token = self._authenticate()
                if not token:
                    break

                time.sleep(self.delay_seconds)
                resp = httpx.get(
                    f"{self.BASE_URL}/search/companyList",
                    params={
                        "addressRegion": state,
                        "revenueMin": str(int(settings.ebitda_floor)),
                        "revenueMax": str(int(settings.max_purchase_price * 3)),
                        "employeesMin": "5",
                        "employeesMax": "100",
                        "pageSize": "25",
                    },
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/json",
                    },
                    timeout=30,
                )
                resp.raise_for_status()
                data = resp.json()

                for candidate in data.get("searchCandidates", []):
                    org = candidate.get("organization", {})
                    name = org.get("primaryName", "Unknown")
                    duns = org.get("duns", "")
                    addr = org.get("primaryAddress", {})

                    all_businesses.append(Business(
                        source=self.SOURCE_NAME,
                        source_url=f"https://www.dnb.com/business-directory/company-profiles.{duns}.html",
                        title=name,
                        location_state=addr.get("addressRegion", {}).get("abbreviatedName"),
                        location_city=addr.get("addressLocality", {}).get("name"),
                        industry=org.get("primaryIndustryCode", {}).get("description"),
                        description=f"D&B Hoovers prospect: {name} ({state})",
                        scraped_at=datetime.utcnow(),
                        raw_data={"duns": duns},
                    ))

                logger.info(f"[{self.SOURCE_NAME}] {state}: {len(data.get('searchCandidates', []))} prospects")

            except Exception as e:
                logger.error(f"[{self.SOURCE_NAME}] Prospect search failed for {state}: {e}")

        self._log_results(all_businesses)
        return all_businesses

    def _parse_search_results(self, html: str) -> list[str]:
        return []

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        return None
