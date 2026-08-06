"""PhantomBuster LinkedIn integration for off-market deal sourcing.

Pulls results from PhantomBuster Phantoms (LinkedIn Sales Navigator Search
Export, LinkedIn Search Export, LinkedIn Profile Scraper) and converts them
into Business objects for scoring and outreach.

Setup:
  1. Create a Phantom in PhantomBuster dashboard (e.g. Sales Navigator Search Export)
  2. Configure search filters (title=Owner/CEO, location=target states, etc.)
  3. Run the Phantom at least once to generate results
  4. This scraper pulls the latest results via the PhantomBuster API
"""

import csv
import io
import time
from datetime import datetime
from typing import Optional

import httpx
from loguru import logger

from src.models import Business
from src.scrapers.base import APIBaseScraper
from src.scrapers.registry import register_scraper

# Map common LinkedIn industries to our format
INDUSTRY_MAP = {
    "construction": "Construction",
    "manufacturing": "Manufacturing",
    "health care": "Healthcare",
    "healthcare": "Healthcare",
    "information technology": "IT / Technology",
    "retail": "Retail",
    "wholesale": "Wholesale / Distribution",
    "transportation": "Transportation / Logistics",
    "hospitality": "Hospitality",
    "food & beverages": "Food & Beverage",
    "real estate": "Real Estate",
    "professional services": "Professional Services",
    "financial services": "Financial Services",
    "automotive": "Automotive",
    "education": "Education",
}

# US state name to code mapping
STATE_NAME_TO_CODE = {
    "nevada": "NV", "texas": "TX", "north carolina": "NC",
    "arizona": "AZ", "utah": "UT", "georgia": "GA",
    "florida": "FL", "california": "CA", "colorado": "CO",
    "ohio": "OH", "new york": "NY", "illinois": "IL",
    "michigan": "MI", "minnesota": "MN", "pennsylvania": "PA",
    "virginia": "VA", "washington": "WA", "oregon": "OR",
    "tennessee": "TN", "south carolina": "SC", "alabama": "AL",
    "louisiana": "LA", "oklahoma": "OK", "kentucky": "KY",
    "indiana": "IN", "missouri": "MO", "maryland": "MD",
    "wisconsin": "WI", "connecticut": "CT", "iowa": "IA",
    "arkansas": "AR", "kansas": "KS", "mississippi": "MS",
    "nebraska": "NE", "new mexico": "NM", "idaho": "ID",
    "hawaii": "HI", "maine": "ME", "montana": "MT",
    "new hampshire": "NH", "rhode island": "RI", "delaware": "DE",
    "south dakota": "SD", "north dakota": "ND", "alaska": "AK",
    "vermont": "VT", "west virginia": "WV", "wyoming": "WY",
    "district of columbia": "DC",
}


@register_scraper
class PhantomBusterScraper(APIBaseScraper):
    """Pull off-market leads from PhantomBuster LinkedIn Phantoms."""

    SOURCE_NAME = "phantombuster"
    BASE_URL = "https://api.phantombuster.com/api/v2"
    TIER = "offmarket"

    def __init__(self, delay_seconds: float = 1.0, **kwargs):
        super().__init__(delay_seconds=delay_seconds, **kwargs)
        self._api_key: Optional[str] = None
        self._http: Optional[httpx.Client] = None

    def _get_client(self) -> httpx.Client:
        """Get authenticated httpx client."""
        if self._http is None:
            from src.config import get_settings
            settings = get_settings()
            self._api_key = settings.phantombuster_api_key
            if not self._api_key:
                raise RuntimeError("PHANTOMBUSTER_API_KEY not set in .env")
            self._http = httpx.Client(
                headers={
                    "X-Phantombuster-Key-1": self._api_key,
                    "Accept": "application/json",
                },
                timeout=30,
            )
        return self._http

    def scrape(self, states=None, min_cash_flow=None, max_pages=5) -> list[Business]:
        """Pull results from all PhantomBuster agents.

        Each Phantom (agent) in your account is checked for results.
        LinkedIn leads are converted to Business objects.
        """
        all_leads: list[Business] = []
        target_states = states or ["TX", "NC", "NV"]

        try:
            client = self._get_client()

            # Fetch all agents
            agents = self._fetch_agents(client)
            if not agents:
                logger.warning(f"[{self.SOURCE_NAME}] No Phantoms found on account")
                return []

            logger.info(f"[{self.SOURCE_NAME}] Found {len(agents)} Phantom(s)")

            for agent in agents:
                agent_id = agent.get("id")
                agent_name = agent.get("name", "Unknown")
                logger.info(f"[{self.SOURCE_NAME}] Processing: {agent_name} (ID: {agent_id})")

                # Get the latest result CSV/JSON
                results = self._fetch_agent_results(client, agent_id)
                if not results:
                    logger.info(f"[{self.SOURCE_NAME}] No results for {agent_name}")
                    continue

                logger.info(f"[{self.SOURCE_NAME}] {agent_name}: {len(results)} raw leads")

                for lead in results:
                    business = self._lead_to_business(lead, target_states)
                    if business and not self.should_skip(business.source_url):
                        all_leads.append(business)

        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Error: {e}")

        self._log_results(all_leads)
        return all_leads

    def _fetch_agents(self, client: httpx.Client) -> list[dict]:
        """Fetch all agents from PhantomBuster."""
        try:
            resp = client.get(f"{self.BASE_URL}/agents/fetch-all")
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Failed to fetch agents: {e}")
            return []

    def _fetch_agent_results(self, client: httpx.Client, agent_id: str) -> list[dict]:
        """Fetch the latest results from a PhantomBuster agent.

        Gets the most recent container, extracts the S3 CSV/JSON URL from
        the result object, and downloads the file.
        """
        try:
            # Get the most recent container for this agent
            resp = client.get(
                f"{self.BASE_URL}/agents/fetch-output",
                params={"id": agent_id},
            )
            resp.raise_for_status()
            output = resp.json()
            container_id = output.get("containerId")

            if not container_id:
                logger.warning(f"[{self.SOURCE_NAME}] No container found for agent {agent_id}")
                return []

            # Fetch result object — contains the S3 CSV/JSON URL
            resp = client.get(
                f"{self.BASE_URL}/containers/fetch-result-object",
                params={"id": container_id},
            )
            resp.raise_for_status()
            result = resp.json()

            # resultObject is a JSON string with csvURL and jsonUrl
            import json as _json
            result_str = result.get("resultObject", "")
            if not result_str:
                return []

            result_obj = _json.loads(result_str) if isinstance(result_str, str) else result_str

            # Prefer CSV, fallback to JSON
            csv_url = result_obj.get("csvURL") or result_obj.get("csvUrl")
            json_url = result_obj.get("jsonUrl") or result_obj.get("jsonURL")

            if csv_url:
                file_resp = httpx.get(csv_url, timeout=60, follow_redirects=True)
                if file_resp.status_code == 200:
                    return self._parse_csv(file_resp.text)

            if json_url:
                file_resp = httpx.get(json_url, timeout=60, follow_redirects=True)
                if file_resp.status_code == 200:
                    data = file_resp.json()
                    return data if isinstance(data, list) else [data]

            return []

        except Exception as e:
            logger.warning(f"[{self.SOURCE_NAME}] Failed to fetch results for agent {agent_id}: {e}")
            return []

    def _parse_csv(self, csv_text: str) -> list[dict]:
        """Parse PhantomBuster CSV output into list of dicts."""
        results = []
        reader = csv.DictReader(io.StringIO(csv_text))
        for row in reader:
            results.append(dict(row))
        return results

    def _lead_to_business(self, lead: dict, target_states: list[str]) -> Optional[Business]:
        """Convert a PhantomBuster LinkedIn lead into a Business object.

        PhantomBuster CSV columns vary by Phantom but commonly include:
        - linkedInUrl / profileUrl / linkedinProfileUrl
        - firstName, lastName, fullName
        - title / currentJobTitle
        - companyName / company
        - companyUrl / companyLinkedinUrl
        - location / city / state
        - industry / companyIndustry
        - companySize / employeeCount / companyEmployeeCount
        - description / summary / headline
        - email / emailAddress
        - phoneNumber / phone
        """
        try:
            # Extract name
            full_name = (
                lead.get("fullName")
                or lead.get("name")
                or f"{lead.get('firstName', '')} {lead.get('lastName', '')}".strip()
            )
            if not full_name or full_name == " ":
                return None

            # Extract company
            company = (
                lead.get("companyName")
                or lead.get("company")
                or lead.get("currentCompanyName")
                or ""
            )

            # Extract title/role
            title = (
                lead.get("title")
                or lead.get("currentJobTitle")
                or lead.get("headline")
                or lead.get("occupation")
                or ""
            )

            # Only keep leads where person is an owner/decision-maker
            owner_titles = ["owner", "ceo", "founder", "president", "principal", "partner", "managing"]
            title_lower = title.lower()
            is_owner = any(t in title_lower for t in owner_titles)
            if not is_owner and company:
                # Still include if we have company data — Claude scoring will filter
                pass
            elif not is_owner:
                return None

            # Extract location
            location = (
                lead.get("location")
                or lead.get("city")
                or lead.get("companyLocation")
                or ""
            )
            state_code = self._extract_state(location)

            # Filter by target states if state is known
            if state_code and state_code not in target_states:
                return None

            # Extract industry
            industry_raw = (
                lead.get("industry")
                or lead.get("companyIndustry")
                or ""
            )
            industry = INDUSTRY_MAP.get(industry_raw.lower(), industry_raw) if industry_raw else None

            # Extract employee count
            employees = None
            emp_text = (
                lead.get("companySize")
                or lead.get("employeeCount")
                or lead.get("companyEmployeeCount")
                or lead.get("companyEmployeesOnLinkedIn")
                or ""
            )
            if emp_text:
                employees = self._parse_employee_count(str(emp_text))

            # LinkedIn URL as source
            linkedin_url = (
                lead.get("linkedInUrl")
                or lead.get("profileUrl")
                or lead.get("linkedinProfileUrl")
                or lead.get("baseUrl")
                or ""
            )

            # Company LinkedIn URL
            company_url = (
                lead.get("companyUrl")
                or lead.get("companyLinkedinUrl")
                or ""
            )

            # Email
            email = (
                lead.get("email")
                or lead.get("emailAddress")
                or lead.get("mail")
                or None
            )

            # Phone
            phone = (
                lead.get("phoneNumber")
                or lead.get("phone")
                or None
            )

            # Build description from available data
            desc_parts = []
            if title:
                desc_parts.append(f"Role: {title}")
            if company:
                desc_parts.append(f"Company: {company}")
            if industry_raw:
                desc_parts.append(f"Industry: {industry_raw}")
            if emp_text:
                desc_parts.append(f"Company Size: {emp_text}")
            summary = lead.get("summary") or lead.get("description") or lead.get("headline") or ""
            if summary:
                desc_parts.append(f"About: {summary}")
            description = " | ".join(desc_parts) if desc_parts else f"LinkedIn lead: {full_name}"

            # Extract city from location
            city = None
            if location:
                parts = [p.strip() for p in location.split(",")]
                if parts:
                    city = parts[0]

            # Build listing title
            listing_title = f"{company} — {full_name} ({title})" if company else f"{full_name} ({title})"

            source_url = linkedin_url or company_url or f"https://linkedin.com/search?name={full_name}"

            return Business(
                source=self.SOURCE_NAME,
                source_url=source_url,
                title=listing_title,
                industry=industry,
                location_state=state_code,
                location_city=city,
                description=description,
                broker_name=full_name,
                broker_email=email,
                employees=employees,
                scraped_at=datetime.utcnow(),
                raw_data={
                    "linkedin_url": linkedin_url,
                    "company_url": company_url,
                    "phone": phone,
                    "title": title,
                    "company": company,
                    "full_name": full_name,
                    "source": "phantombuster_linkedin",
                },
            )
        except Exception as e:
            logger.warning(f"[{self.SOURCE_NAME}] Failed to parse lead: {e}")
            return None

    def _extract_state(self, location: str) -> Optional[str]:
        """Extract US state code from a location string like 'Dallas, Texas'."""
        if not location:
            return None
        location_lower = location.lower().strip()

        # Check for state codes directly (e.g. "TX", "Dallas, TX")
        parts = [p.strip() for p in location.split(",")]
        for part in parts:
            upper = part.strip().upper()
            if len(upper) == 2 and upper in STATE_NAME_TO_CODE.values():
                return upper

        # Check for full state names
        for name, code in STATE_NAME_TO_CODE.items():
            if name in location_lower:
                return code

        return None

    @staticmethod
    def _parse_employee_count(text: str) -> Optional[int]:
        """Parse employee count from LinkedIn format like '11-50' or '51-200'."""
        if not text:
            return None
        text = text.strip()
        # Handle range format: "11-50", "51-200"
        if "-" in text:
            parts = text.split("-")
            try:
                # Use the upper bound
                return int(parts[-1].strip().replace(",", "").replace("+", ""))
            except ValueError:
                pass
        # Handle single number
        digits = "".join(c for c in text if c.isdigit())
        return int(digits) if digits else None

    def _parse_search_results(self, html: str) -> list[str]:
        return []  # Not used — API-based

    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        return None  # Not used — API-based

    def launch_phantom(self, agent_id: str) -> Optional[str]:
        """Launch a Phantom and return the container ID.

        Use this to trigger a fresh run from the CLI.
        """
        try:
            client = self._get_client()
            resp = client.post(
                f"{self.BASE_URL}/agents/launch",
                json={"id": agent_id},
            )
            resp.raise_for_status()
            data = resp.json()
            container_id = data.get("containerId")
            logger.info(f"[{self.SOURCE_NAME}] Launched agent {agent_id}, container: {container_id}")
            return container_id
        except Exception as e:
            logger.error(f"[{self.SOURCE_NAME}] Failed to launch agent {agent_id}: {e}")
            return None

    def cleanup(self) -> None:
        """Close HTTP client."""
        if self._http:
            self._http.close()
            self._http = None
