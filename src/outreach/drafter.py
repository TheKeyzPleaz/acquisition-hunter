"""Claude-powered outreach email drafting."""

import anthropic
from loguru import logger

from src.config import PROMPTS_DIR, get_settings
from src.models import Business, ScoreBreakdown


class OutreachDrafter:
    """Drafts personalized outreach emails for high-scoring deals."""

    def __init__(self):
        self.settings = get_settings()
        self.client = anthropic.Anthropic(api_key=self.settings.anthropic_api_key)
        self.system_prompt = self._load_prompt()

    def _load_prompt(self) -> str:
        prompt_path = PROMPTS_DIR / "outreach_prompt.md"
        return prompt_path.read_text()

    def draft(self, business: Business, score: ScoreBreakdown) -> str:
        """Draft an outreach email for a high-scoring business.

        Args:
            business: The business listing.
            score: The scoring breakdown.

        Returns:
            Email body text.
        """
        context = self._build_context(business, score)

        logger.info(f"Drafting outreach for: {business.title}")

        message = self.client.messages.create(
            model=self.settings.scoring_model,
            max_tokens=500,
            system=self.system_prompt,
            messages=[
                {
                    "role": "user",
                    "content": (
                        f"Draft an outreach email for this business:\n\n{context}"
                    ),
                }
            ],
        )

        input_tokens = message.usage.input_tokens
        output_tokens = message.usage.output_tokens
        logger.info(
            f"Outreach API call — input: {input_tokens} tokens, "
            f"output: {output_tokens} tokens"
        )

        email_text = message.content[0].text.strip()
        logger.info(f"Outreach drafted for: {business.title} ({len(email_text)} chars)")

        return email_text

    def _build_context(self, business: Business, score: ScoreBreakdown) -> str:
        """Build context string for the outreach prompt."""
        parts = [
            "## Business Details",
            f"**Title:** {business.title}",
            f"**Source:** {business.source}",
        ]

        if business.asking_price:
            parts.append(f"**Asking Price:** ${business.asking_price:,.0f}")
        if business.revenue:
            parts.append(f"**Revenue:** ${business.revenue:,.0f}")
        if business.cash_flow:
            parts.append(f"**Cash Flow:** ${business.cash_flow:,.0f}")
        if business.industry:
            parts.append(f"**Industry:** {business.industry}")
        if business.location_state:
            location = business.location_state
            if business.location_city:
                location = f"{business.location_city}, {business.location_state}"
            parts.append(f"**Location:** {location}")
        if business.broker_name:
            parts.append(f"**Broker Name:** {business.broker_name}")
        if business.year_established:
            parts.append(f"**Year Established:** {business.year_established}")
        if business.employees:
            parts.append(f"**Employees:** {business.employees}")

        parts.append(f"\n**Description:**\n{business.description[:1000]}")

        parts.append("\n## Score Analysis")
        parts.append(f"**Total Score:** {score.total_score}/100 ({score.verdict.value})")
        parts.append(f"**Quick Take:** {score.quick_take}")

        if score.green_flags:
            parts.append(f"**Green Flags:** {', '.join(score.green_flags)}")

        return "\n".join(parts)
