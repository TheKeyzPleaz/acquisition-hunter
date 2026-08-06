"""Google Places API enrichment — business verification, ratings, years in operation.

Uses the Google Places API (via googlemaps library) to verify businesses exist,
get ratings/reviews, phone numbers, and operational status. Free $200/month credit.

Setup:
  1. Go to console.cloud.google.com
  2. Enable "Places API" and "Places API (New)"
  3. Create an API key
  4. Set GOOGLE_PLACES_API_KEY in .env
"""

from datetime import datetime
from typing import Optional

import googlemaps
from loguru import logger

from src.config import get_settings
from src.models import Business
from src.scrapers.base import APIBaseScraper
from src.scrapers.registry import register_scraper


@register_scraper
class GooglePlacesEnricher(APIBaseScraper):
    SOURCE_NAME = "google_places"
    TIER = "enrichment"

    def __init__(self, delay_seconds: float = 0.5, **kwargs):
        super().__init__(delay_seconds=delay_seconds, **kwargs)
        settings = get_settings()
        self.api_key = settings.google_places_api_key or ""
        self._client = None

    def _get_client(self) -> Optional[googlemaps.Client]:
        """Get authenticated Google Maps client."""
        if self._client is None and self.api_key:
            try:
                self._client = googlemaps.Client(key=self.api_key)
            except Exception as e:
                logger.error(f"[{self.SOURCE_NAME}] Failed to create client: {e}")
        return self._client

    def enrich(self, business: Business) -> Business:
        """Enrich a Business with Google Places data."""
        if not self.api_key:
            return business

        client = self._get_client()
        if not client:
            return business

        # Build search query from business info
        search_parts = []
        # Use company name from raw_data if available (PhantomBuster leads)
        company = None
        if business.raw_data:
            company = business.raw_data.get("company")
        if company:
            search_parts.append(company)
        else:
            # Clean listing title for search
            search_name = business.title
            for noise in ["for sale", "business for sale", "listing", "opportunity",
                          "sba pre-qualified:", " — ", " - "]:
                search_name = search_name.lower().replace(noise, "").strip()
            if search_name:
                search_parts.append(search_name)

        if business.location_city:
            search_parts.append(business.location_city)
        if business.location_state:
            search_parts.append(business.location_state)

        if not search_parts:
            return business

        query = ", ".join(search_parts)

        try:
            import time
            time.sleep(self.delay_seconds)

            # Search for the business
            result = client.find_place(
                input=query,
                input_type="textquery",
                fields=["place_id", "name", "formatted_address", "business_status",
                         "types", "geometry"],
            )

            candidates = result.get("candidates", [])
            if not candidates:
                logger.debug(f"[{self.SOURCE_NAME}] No match for '{query}'")
                return business

            place_id = candidates[0].get("place_id")
            if not place_id:
                return business

            # Get detailed place info
            time.sleep(self.delay_seconds)
            details = client.place(
                place_id=place_id,
                fields=["name", "formatted_phone_number", "website", "rating",
                         "user_ratings_total", "business_status", "types",
                         "address_components", "opening_hours", "reviews"],
            )

            place = details.get("result", {})
            if not place:
                return business

            # Apply enrichment
            # Phone number
            phone = place.get("formatted_phone_number")
            if phone and not business.broker_phone:
                business.broker_phone = phone

            # Business status verification
            status = place.get("business_status")
            if status and status != "OPERATIONAL":
                # Add to raw_data as a warning
                if business.raw_data is None:
                    business.raw_data = {}
                business.raw_data["google_business_status"] = status

            # Rating info
            rating = place.get("rating")
            review_count = place.get("user_ratings_total")
            if rating or review_count:
                if business.raw_data is None:
                    business.raw_data = {}
                if rating:
                    business.raw_data["google_rating"] = rating
                if review_count:
                    business.raw_data["google_review_count"] = review_count

            # Extract state/city from address components if missing
            for component in place.get("address_components", []):
                types = component.get("types", [])
                if "administrative_area_level_1" in types and not business.location_state:
                    business.location_state = component.get("short_name")
                if "locality" in types and not business.location_city:
                    business.location_city = component.get("long_name")

            # Industry from place types
            place_types = place.get("types", [])
            if not business.industry and place_types:
                # Map Google place types to readable industry
                type_map = {
                    "accounting": "Accounting",
                    "car_repair": "Automotive",
                    "car_wash": "Automotive",
                    "dentist": "Healthcare",
                    "doctor": "Healthcare",
                    "electrician": "Construction / Trades",
                    "general_contractor": "Construction",
                    "gym": "Fitness / Wellness",
                    "hair_care": "Personal Services",
                    "health": "Healthcare",
                    "insurance_agency": "Insurance",
                    "laundry": "Laundry / Cleaning",
                    "lawyer": "Legal Services",
                    "locksmith": "Service / Trades",
                    "moving_company": "Moving / Logistics",
                    "painter": "Construction / Trades",
                    "pet_store": "Pet Services",
                    "plumber": "Plumbing",
                    "real_estate_agency": "Real Estate",
                    "restaurant": "Food & Beverage",
                    "roofing_contractor": "Construction / Trades",
                    "spa": "Personal Services",
                    "storage": "Storage",
                    "travel_agency": "Travel",
                    "veterinary_care": "Veterinary",
                }
                for pt in place_types:
                    if pt in type_map:
                        business.industry = type_map[pt]
                        break

            # Website
            website = place.get("website")
            if website:
                if business.raw_data is None:
                    business.raw_data = {}
                business.raw_data["website"] = website

            logger.info(f"[{self.SOURCE_NAME}] Enriched: {business.title} (rating: {rating}, reviews: {review_count})")

        except Exception as e:
            logger.debug(f"[{self.SOURCE_NAME}] Enrichment failed for '{query}': {e}")

        return business

    def scrape(self, states=None, min_cash_flow=None, max_pages=5) -> list[Business]:
        """Not used for prospecting — Google Places is enrichment only."""
        return []

    def _parse_search_results(self, html: str) -> list[str]:
        return []

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        return None
