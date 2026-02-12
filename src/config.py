"""Settings and environment loading."""

from pathlib import Path
from typing import Optional

from pydantic_settings import BaseSettings
from pydantic import Field


PROJECT_ROOT = Path(__file__).parent.parent
PROMPTS_DIR = PROJECT_ROOT / "prompts"
DATA_DIR = PROJECT_ROOT / "data"


class Settings(BaseSettings):
    """Application settings loaded from .env file."""

    # API Keys
    anthropic_api_key: str = Field(default="", description="Anthropic API key")
    airtable_api_key: Optional[str] = Field(default=None, description="Airtable API key")
    airtable_base_id: Optional[str] = Field(default=None, description="Airtable base ID")
    airtable_table_name: str = Field(default="Deal Pipeline", description="Airtable table name")

    # Scraping
    scrape_delay_seconds: float = Field(default=3.0, description="Delay between scrape requests")

    # Scoring
    max_scoring_per_minute: int = Field(default=10, description="Max Claude API calls per minute for scoring")
    scoring_model: str = Field(default="claude-sonnet-4-20250514", description="Claude model for scoring")

    # Logging
    log_level: str = Field(default="INFO", description="Log level")

    # Database
    sqlite_path: str = Field(default="data/acquisition_hunter.db", description="SQLite database path")

    # Buy Box - Target States
    target_states: list[str] = Field(
        default=["NV", "TX", "NC", "AZ", "UT", "GA"],
        description="Target US states for acquisitions",
    )

    # Buy Box - Financial
    ebitda_floor: float = Field(default=150_000, description="Minimum EBITDA")
    max_purchase_price: float = Field(default=1_000_000, description="Maximum purchase price")
    max_down_payment: float = Field(default=50_000, description="Maximum down payment")

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }

    @property
    def airtable_configured(self) -> bool:
        return bool(self.airtable_api_key and self.airtable_base_id)

    def get_sqlite_path(self) -> Path:
        path = PROJECT_ROOT / self.sqlite_path
        path.parent.mkdir(parents=True, exist_ok=True)
        return path


def get_settings() -> Settings:
    """Load and return application settings."""
    return Settings()
