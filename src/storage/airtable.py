"""Airtable integration for the deal pipeline."""

from typing import Optional

from loguru import logger
from pyairtable import Api

from src.config import get_settings
from src.models import ScoredDeal


class AirtableStorage:
    """Airtable-backed storage for the deal pipeline."""

    def __init__(self):
        self.settings = get_settings()
        if not self.settings.airtable_configured:
            raise RuntimeError(
                "Airtable not configured. Set AIRTABLE_API_KEY and AIRTABLE_BASE_ID in .env"
            )
        api = Api(self.settings.airtable_api_key)
        self.table = api.table(self.settings.airtable_base_id, self.settings.airtable_table_name)

    def add_deal(self, deal: ScoredDeal) -> str:
        """Insert a new scored deal into Airtable.

        Returns the Airtable record ID.
        """
        fields = self._deal_to_fields(deal)

        try:
            record = self.table.create(fields)
            record_id = record["id"]
            logger.info(f"Added to Airtable: {deal.business.title} (record: {record_id})")
            return record_id
        except Exception as e:
            logger.error(f"Failed to add deal to Airtable: {e}")
            raise

    def update_stage(self, record_id: str, stage: str) -> None:
        """Move a deal through the pipeline."""
        try:
            self.table.update(record_id, {"Pipeline Stage": stage})
            logger.info(f"Updated stage to '{stage}' for record {record_id}")
        except Exception as e:
            logger.error(f"Failed to update stage in Airtable: {e}")
            raise

    def get_deals_by_verdict(self, verdict: str) -> list[dict]:
        """Get all deals with a specific verdict."""
        formula = f"{{Verdict}} = '{verdict.capitalize()}'"
        try:
            records = self.table.all(formula=formula)
            return [r["fields"] for r in records]
        except Exception as e:
            logger.error(f"Failed to query Airtable: {e}")
            return []

    def check_exists(self, source_url: str) -> bool:
        """Check if a listing already exists by source URL."""
        formula = f"{{Source URL}} = '{source_url}'"
        try:
            records = self.table.all(formula=formula, max_records=1)
            return len(records) > 0
        except Exception as e:
            logger.error(f"Failed to check Airtable for existing record: {e}")
            return False

    def get_all_source_urls(self) -> set[str]:
        """Get all source URLs for dedup."""
        try:
            records = self.table.all(fields=["Source URL"])
            return {r["fields"].get("Source URL", "") for r in records if r["fields"].get("Source URL")}
        except Exception as e:
            logger.error(f"Failed to get source URLs from Airtable: {e}")
            return set()

    def _deal_to_fields(self, deal: ScoredDeal) -> dict:
        """Convert a ScoredDeal to Airtable field dict."""
        fields = {
            "Business Name": deal.business.title,
            "Source": deal.business.source,
            "Source URL": deal.business.source_url,
            "Industry": deal.business.industry or "",
            "Agent Score": deal.score.total_score,
            "Verdict": deal.score.verdict.value.capitalize(),
            "Quick Take": deal.score.quick_take,
            "Red Flags": "\n".join(f"- {f}" for f in deal.score.red_flags),
            "Green Flags": "\n".join(f"- {f}" for f in deal.score.green_flags),
            "Missing Info": "\n".join(f"- {i}" for i in deal.score.missing_info),
            "Pipeline Stage": deal.pipeline_stage.replace("_", " ").title(),
        }

        if deal.business.location_state:
            fields["State"] = deal.business.location_state
        if deal.business.asking_price:
            fields["Asking Price"] = deal.business.asking_price
        if deal.business.revenue:
            fields["Revenue"] = deal.business.revenue
        if deal.business.cash_flow:
            fields["EBITDA / Cash Flow"] = deal.business.cash_flow
        elif deal.business.ebitda:
            fields["EBITDA / Cash Flow"] = deal.business.ebitda
        if deal.business.broker_name:
            fields["Broker Name"] = deal.business.broker_name
        if deal.business.broker_email:
            fields["Broker Email"] = deal.business.broker_email
        if deal.business.broker_phone:
            fields["Broker Phone"] = deal.business.broker_phone
        if deal.outreach_draft:
            fields["Outreach Draft"] = deal.outreach_draft

        return fields
