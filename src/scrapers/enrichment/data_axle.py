"""DataAxle API enrichment — revenue estimates, employee counts, SIC codes.

DataAxle (formerly InfoUSA/Infogroup) provides business data enrichment.
API Docs: https://developer.data-axle.com/

Used by Sarah Moore (EggsCarton) alongside D&B Hoovers for off-market deal sourcing.
"""

from datetime import datetime
from typing import Optional

from loguru import logger

from src.config import get_settings
from src.models import Business
from src.scrapers.base import APIBaseScraper
from src.scrapers.registry import register_scraper


@register_scraper
class DataAxleEnricher(APIBaseScraper):
    SOURCE_NAME = "data_axle"
    TIER = "enrichment"

    def __init__(self, delay_seconds: float = 1.0, **kwargs):
        super().__init__(delay_seconds=delay_seconds, **kwargs)
        settings = get_settings()
        self.api_key = settings.data_axle_api_key or ""
        self.base_url = settings.data_axle_api_url

    def enrich(self, business: Business) -> Business:
        """Enrich a Business object with DataAxle company data."""
        if not self.api_key:
            logger.warning(f"[{self.SOURCE_NAME}] No API key set (DATA_AXLE_API_KEY)")
            return business

        # Search by business name + location
        match = self._search_business(business)
        if not match:
            return business

        # Apply enrichment
        if business.revenue is None:
            rev = match.get("revenue_range") or match.get("estimated_revenue") or match.get("sales_volume")
            if rev:
                business.revenue = self._parse_revenue(rev)

        if business.employees is None:
            emp = match.get("employee_count") or match.get("employee_size") or match.get("actual_employee_size")
            if emp:
                try:
                    business.employees = int(str(emp).replace(",", ""))
                except (ValueError, TypeError):
                    pass

        if business.industry is None:
            business.industry = (
                match.get("primary_sic_description")
                or match.get("primary_naics_description")
                or match.get("category")
                or match.get("business_description")
            )

        if business.year_established is None:
            yr = match.get("year_started") or match.get("year_established") or match.get("year_first_appeared")
            if yr:
                try:
                    business.year_established = int(yr)
                except (ValueError, TypeError):
                    pass

        if business.location_state is None:
            business.location_state = match.get("state") or match.get("address", {}).get("state")

        if business.location_city is None:
            business.location_city = match.get("city") or match.get("address", {}).get("city")

        # Extract contact info if available
        if business.broker_name is None:
            owner = match.get("contact_name") or match.get("owner_name") or match.get("first_name")
            if owner:
                last = match.get("last_name", "")
                business.broker_name = f"{owner} {last}".strip() if last else owner

        if business.broker_email is None:
            business.broker_email = match.get("email") or match.get("contact_email")

        logger.info(f"[{self.SOURCE_NAME}] Enriched: {business.title}")
        return business

    def _search_business(self, business: Business) -> Optional[dict]:
        """Search DataAxle for a matching business record."""
        import httpx

        search_name = business.title
        # Clean listing title noise
        for noise in ["for sale", "business for sale", "listing", "opportunity", "sba pre-qualified:"]:
            search_name = search_name.lower().replace(noise, "").strip()

        headers = {
            "X-AUTH-TOKEN": self.api_key,
            "Accept": "application/json",
        }

        # Try name + state search first
        params = {"name": search_name, "limit": 5}
        if business.location_state:
            params["state"] = business.location_state
        if business.location_city:
            params["city"] = business.location_city

        try:
            data = self._fetch_json(
                f"{self.base_url}/places/search",
                headers=headers,
            )

            # DataAxle returns results in different formats depending on endpoint
            if data:
                results = (
                    data.get("documents")
                    or data.get("results")
                    or data.get("places")
                    or data.get("data", [])
                )
                if results and isinstance(results, list):
                    return results[0]

        except Exception as e:
            logger.debug(f"[{self.SOURCE_NAME}] Search failed for '{search_name}': {e}")

        return None

    def scrape(self, states=None, min_cash_flow=None, max_pages=5) -> list[Business]:
        """DataAxle can also prospect for businesses in target states.

        Searches for companies matching acquisition criteria.
        """
        if not self.api_key:
            logger.warning(f"[{self.SOURCE_NAME}] No API key — skipping prospecting")
            return []

        settings = get_settings()
        states = states or settings.target_states
        all_businesses: list[Business] = []

        headers = {
            "X-AUTH-TOKEN": self.api_key,
            "Accept": "application/json",
        }

        for state in states:
            try:
                data = self._fetch_json(
                    f"{self.base_url}/places/search?"
                    f"state={state}"
                    f"&revenue_min={int(settings.ebitda_floor)}"
                    f"&revenue_max={int(settings.max_purchase_price * 3)}"
                    f"&employee_min=5&employee_max=100"
                    f"&limit=25",
                    headers=headers,
                )

                if not data:
                    continue

                results = data.get("documents") or data.get("results") or data.get("data", [])
                for record in results:
                    name = record.get("name") or record.get("company_name") or "Unknown"
                    all_businesses.append(Business(
                        source=self.SOURCE_NAME,
                        source_url=f"https://www.data-axle.com/lookup/{record.get('id', '')}",
                        title=name,
                        revenue=self._parse_revenue(record.get("revenue_range") or record.get("sales_volume")),
                        employees=self._safe_int(record.get("employee_count")),
                        industry=record.get("primary_sic_description") or record.get("category"),
                        location_state=record.get("state"),
                        location_city=record.get("city"),
                        year_established=self._safe_int(record.get("year_started")),
                        description=f"DataAxle prospect: {name} ({state})",
                        scraped_at=datetime.utcnow(),
                        raw_data=record,
                    ))

                logger.info(f"[{self.SOURCE_NAME}] {state}: {len(results)} prospects")

            except Exception as e:
                logger.error(f"[{self.SOURCE_NAME}] Prospect search failed for {state}: {e}")

        self._log_results(all_businesses)
        return all_businesses

    def _parse_search_results(self, html: str) -> list[str]:
        return []

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        return None

    @staticmethod
    def _parse_revenue(val) -> Optional[float]:
        if val is None:
            return None
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, str):
            cleaned = val.replace("$", "").replace(",", "").strip()
            # Handle ranges like "$1M-$5M"
            if "-" in cleaned:
                parts = cleaned.split("-")
                try:
                    low = parts[0].strip()
                    if "m" in low.lower():
                        return float(low.lower().replace("m", "")) * 1_000_000
                    if "k" in low.lower():
                        return float(low.lower().replace("k", "")) * 1_000
                    return float(low)
                except ValueError:
                    pass
            try:
                if "m" in cleaned.lower():
                    return float(cleaned.lower().replace("m", "")) * 1_000_000
                if "k" in cleaned.lower():
                    return float(cleaned.lower().replace("k", "")) * 1_000
                return float(cleaned)
            except ValueError:
                pass
        return None

    @staticmethod
    def _safe_int(val) -> Optional[int]:
        if val is None:
            return None
        try:
            return int(str(val).replace(",", ""))
        except (ValueError, TypeError):
            return None
