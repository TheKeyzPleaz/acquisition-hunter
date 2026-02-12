"""Claude-powered scoring engine for business listings."""

import json
import time
from pathlib import Path

import anthropic
from loguru import logger

from src.config import PROMPTS_DIR, get_settings
from src.models import Business, DealVerdict, ScoreBreakdown


class Scorer:
    """Scores business listings against buy box criteria using Claude."""

    def __init__(self):
        self.settings = get_settings()
        self.client = anthropic.Anthropic(api_key=self.settings.anthropic_api_key)
        self.system_prompt = self._load_prompt()
        self._call_times: list[float] = []

    def _load_prompt(self) -> str:
        prompt_path = PROMPTS_DIR / "scoring_prompt.md"
        return prompt_path.read_text()

    def _throttle(self) -> None:
        """Enforce rate limit of max_scoring_per_minute calls per minute."""
        now = time.time()
        # Remove timestamps older than 60 seconds
        self._call_times = [t for t in self._call_times if now - t < 60]

        if len(self._call_times) >= self.settings.max_scoring_per_minute:
            wait_time = 60 - (now - self._call_times[0])
            if wait_time > 0:
                logger.info(f"Rate limit reached, waiting {wait_time:.1f}s...")
                time.sleep(wait_time)

        self._call_times.append(time.time())

    def score(self, business: Business) -> ScoreBreakdown:
        """Score a single business listing.

        Args:
            business: The business listing to score.

        Returns:
            ScoreBreakdown with detailed scoring.
        """
        self._throttle()

        listing_text = self._format_listing(business)

        logger.info(f"Scoring: {business.title} ({business.source_url})")

        message = self.client.messages.create(
            model=self.settings.scoring_model,
            max_tokens=2000,
            system=self.system_prompt,
            messages=[
                {
                    "role": "user",
                    "content": f"Score this business listing:\n\n{listing_text}",
                }
            ],
        )

        # Log token usage
        input_tokens = message.usage.input_tokens
        output_tokens = message.usage.output_tokens
        logger.info(
            f"Scoring API call — input: {input_tokens} tokens, "
            f"output: {output_tokens} tokens"
        )

        # Parse response
        response_text = message.content[0].text
        score = self._parse_response(response_text)

        logger.info(
            f"Scored {business.title}: {score.total_score}/100 ({score.verdict.value})"
        )

        return score

    def _format_listing(self, business: Business) -> str:
        """Format a Business object into text for Claude."""
        parts = [
            f"**Title:** {business.title}",
            f"**Source:** {business.source}",
            f"**URL:** {business.source_url}",
        ]

        if business.asking_price:
            parts.append(f"**Asking Price:** ${business.asking_price:,.0f}")
        if business.revenue:
            parts.append(f"**Annual Revenue:** ${business.revenue:,.0f}")
        if business.cash_flow:
            parts.append(f"**Cash Flow (SDE):** ${business.cash_flow:,.0f}")
        if business.ebitda:
            parts.append(f"**EBITDA:** ${business.ebitda:,.0f}")
        if business.industry:
            parts.append(f"**Industry:** {business.industry}")
        if business.location_state:
            location = business.location_state
            if business.location_city:
                location = f"{business.location_city}, {business.location_state}"
            parts.append(f"**Location:** {location}")
        if business.year_established:
            parts.append(f"**Year Established:** {business.year_established}")
        if business.employees:
            parts.append(f"**Employees:** {business.employees}")
        if business.is_franchise is not None:
            parts.append(f"**Franchise:** {'Yes' if business.is_franchise else 'No'}")
        if business.real_estate_included is not None:
            parts.append(f"**Real Estate Included:** {'Yes' if business.real_estate_included else 'No'}")
        if business.seller_financing is not None:
            parts.append(f"**Seller Financing Mentioned:** {'Yes' if business.seller_financing else 'No'}")
        if business.broker_name:
            parts.append(f"**Broker:** {business.broker_name}")

        parts.append(f"\n**Description:**\n{business.description}")

        return "\n".join(parts)

    def _parse_response(self, response_text: str) -> ScoreBreakdown:
        """Parse Claude's JSON response into a ScoreBreakdown."""
        # Strip markdown code fences if present
        text = response_text.strip()
        if text.startswith("```"):
            lines = text.split("\n")
            # Remove first and last lines (```json and ```)
            lines = [l for l in lines[1:] if not l.strip() == "```"]
            text = "\n".join(lines)

        data = json.loads(text)

        # Ensure verdict is a valid enum
        verdict_str = data.get("verdict", "pass").lower()
        try:
            verdict = DealVerdict(verdict_str)
        except ValueError:
            verdict = DealVerdict.PASS

        return ScoreBreakdown(
            ebitda_score=data["ebitda_score"],
            ebitda_notes=data["ebitda_notes"],
            price_score=data["price_score"],
            price_notes=data["price_notes"],
            owner_dependency_score=data["owner_dependency_score"],
            owner_dependency_notes=data["owner_dependency_notes"],
            industry_stability_score=data["industry_stability_score"],
            industry_stability_notes=data["industry_stability_notes"],
            geographic_fit_score=data["geographic_fit_score"],
            geographic_fit_notes=data["geographic_fit_notes"],
            competitive_moat_score=data["competitive_moat_score"],
            competitive_moat_notes=data["competitive_moat_notes"],
            deal_structure_score=data["deal_structure_score"],
            deal_structure_notes=data["deal_structure_notes"],
            total_score=data["total_score"],
            verdict=verdict,
            quick_take=data["quick_take"],
            red_flags=data.get("red_flags", []),
            green_flags=data.get("green_flags", []),
            missing_info=data.get("missing_info", []),
            suggested_next_step=data.get("suggested_next_step", ""),
        )
