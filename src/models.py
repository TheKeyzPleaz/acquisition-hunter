"""Data models for business listings, scoring, and deals."""

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class DealVerdict(str, Enum):
    PRIORITY = "priority"       # 70-100
    REVIEW = "review"           # 50-69
    WATCHLIST = "watchlist"     # 30-49
    PASS = "pass"               # 0-29


class Business(BaseModel):
    """A business listing scraped from a marketplace."""

    source: str                                    # bizbuysell, bizquest, etc.
    source_url: str                                # Original listing URL
    title: str                                     # Listing title
    asking_price: Optional[float] = None           # Asking price in dollars
    revenue: Optional[float] = None                # Annual revenue
    cash_flow: Optional[float] = None              # SDE or EBITDA stated
    ebitda: Optional[float] = None                 # EBITDA if separately stated
    industry: Optional[str] = None
    location_state: Optional[str] = None
    location_city: Optional[str] = None
    description: str                               # Full listing description
    broker_name: Optional[str] = None
    broker_email: Optional[str] = None
    broker_phone: Optional[str] = None
    year_established: Optional[int] = None
    employees: Optional[int] = None
    is_franchise: Optional[bool] = None
    real_estate_included: Optional[bool] = None
    seller_financing: Optional[bool] = None        # Mentioned in listing?
    scraped_at: datetime = Field(default_factory=datetime.utcnow)
    raw_data: Optional[dict] = None                # Original scraped fields


class ScoreBreakdown(BaseModel):
    """Detailed scoring against buy box criteria."""

    ebitda_score: int = Field(ge=0, le=25)                    # /25
    ebitda_notes: str
    price_score: int = Field(ge=0, le=20)                     # /20
    price_notes: str
    owner_dependency_score: int = Field(ge=0, le=15)          # /15
    owner_dependency_notes: str
    industry_stability_score: int = Field(ge=0, le=15)        # /15
    industry_stability_notes: str
    geographic_fit_score: int = Field(ge=0, le=10)            # /10
    geographic_fit_notes: str
    competitive_moat_score: int = Field(ge=0, le=10)          # /10
    competitive_moat_notes: str
    deal_structure_score: int = Field(ge=0, le=5)             # /5
    deal_structure_notes: str
    total_score: int = Field(ge=0, le=100)                    # /100
    verdict: DealVerdict
    quick_take: str                                            # 2-3 sentence summary
    red_flags: list[str]
    green_flags: list[str]
    missing_info: list[str]
    suggested_next_step: str


class ScoredDeal(BaseModel):
    """A business with its score attached."""

    business: Business
    score: ScoreBreakdown
    outreach_draft: Optional[str] = None          # Auto-generated for 70+ scores
    pipeline_stage: str = "lead_identified"
    airtable_record_id: Optional[str] = None
    scored_at: datetime = Field(default_factory=datetime.utcnow)
