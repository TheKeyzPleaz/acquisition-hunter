# CLAUDE.md — Acquisition Hunter Agent

## Project Overview

Build an AI-powered business acquisition agent called **Acquisition Hunter** that autonomously scrapes business-for-sale listings, scores them against a defined buy box, stores results in Airtable, and drafts personalized outreach emails for high-scoring deals. This replicates the work of 50 interns over 18 months — compressed into an automated system.

The agent runs locally via Python and is designed to be deployed to cloud later.

---

## Tech Stack

- **Language:** Python 3.11+
- **AI:** Anthropic Claude API (claude-sonnet-4-20250514) for scoring and outreach drafting
- **Scraping:** `httpx` + `beautifulsoup4` for listing extraction, `playwright` for JavaScript-rendered pages
- **Database:** Airtable API (via `pyairtable`) as the deal pipeline/CRM
- **Scheduling:** `schedule` library for local cron-like runs (later: cloud cron)
- **Config:** `.env` file for API keys, `pydantic` for settings validation
- **Logging:** `loguru` for structured logging
- **CLI:** `typer` for command-line interface

---

## Project Structure

```
acquisition-hunter/
├── CLAUDE.md                  # This file — project spec
├── README.md                  # Setup instructions
├── .env.example               # Template for API keys
├── .env                       # Actual keys (gitignored)
├── pyproject.toml             # Dependencies
├── src/
│   ├── __init__.py
│   ├── main.py                # CLI entry point
│   ├── config.py              # Settings and env loading
│   ├── models.py              # Data models (Business, Score, etc.)
│   ├── scrapers/
│   │   ├── __init__.py
│   │   ├── base.py            # Abstract scraper interface
│   │   ├── bizbuysell.py      # BizBuySell scraper
│   │   ├── bizquest.py        # BizQuest scraper
│   │   └── businessbroker.py  # BusinessBroker.net scraper
│   ├── scoring/
│   │   ├── __init__.py
│   │   └── scorer.py          # Claude-powered scoring engine
│   ├── outreach/
│   │   ├── __init__.py
│   │   └── drafter.py         # Claude-powered outreach email drafting
│   ├── storage/
│   │   ├── __init__.py
│   │   ├── airtable.py        # Airtable integration
│   │   └── local_db.py        # SQLite fallback for local dev
│   ├── pipeline/
│   │   ├── __init__.py
│   │   └── runner.py          # Orchestrates: scrape → score → store → draft
│   └── utils/
│       ├── __init__.py
│       └── dedup.py           # Deduplication logic
├── prompts/
│   ├── scoring_prompt.md      # System prompt for the scoring agent
│   └── outreach_prompt.md     # System prompt for outreach drafting
├── tests/
│   ├── test_scrapers.py
│   ├── test_scorer.py
│   └── test_pipeline.py
└── data/
    └── sample_listings.json   # Test data for development
```

---

## Core Data Model

```python
from pydantic import BaseModel
from enum import Enum
from datetime import datetime
from typing import Optional

class DealVerdict(str, Enum):
    PRIORITY = "priority"       # 70-100
    REVIEW = "review"           # 50-69
    WATCHLIST = "watchlist"     # 30-49
    PASS = "pass"               # 0-29

class Business(BaseModel):
    """A business listing scraped from a marketplace."""
    source: str                          # bizbuysell, bizquest, etc.
    source_url: str                      # Original listing URL
    title: str                           # Listing title
    asking_price: Optional[float]        # Asking price in dollars
    revenue: Optional[float]             # Annual revenue
    cash_flow: Optional[float]           # SDE or EBITDA stated
    ebitda: Optional[float]              # EBITDA if separately stated
    industry: Optional[str]
    location_state: Optional[str]
    location_city: Optional[str]
    description: str                     # Full listing description
    broker_name: Optional[str]
    broker_email: Optional[str]
    year_established: Optional[int]
    employees: Optional[int]
    is_franchise: Optional[bool]
    real_estate_included: Optional[bool]
    seller_financing: Optional[bool]     # Mentioned in listing?
    scraped_at: datetime
    raw_data: Optional[dict]             # Original scraped fields

class ScoreBreakdown(BaseModel):
    """Detailed scoring against buy box criteria."""
    ebitda_score: int                    # /25
    ebitda_notes: str
    price_score: int                     # /20
    price_notes: str
    owner_dependency_score: int          # /15
    owner_dependency_notes: str
    industry_stability_score: int        # /15
    industry_stability_notes: str
    geographic_fit_score: int            # /10
    geographic_fit_notes: str
    competitive_moat_score: int          # /10
    competitive_moat_notes: str
    deal_structure_score: int            # /5
    deal_structure_notes: str
    total_score: int                     # /100
    verdict: DealVerdict
    quick_take: str                      # 2-3 sentence summary
    red_flags: list[str]
    green_flags: list[str]
    missing_info: list[str]
    suggested_next_step: str

class ScoredDeal(BaseModel):
    """A business with its score attached."""
    business: Business
    score: ScoreBreakdown
    outreach_draft: Optional[str] = None # Auto-generated for 70+ scores
    pipeline_stage: str = "lead_identified"
    airtable_record_id: Optional[str] = None
    scored_at: datetime
```

---

## Buy Box Criteria (Hardcoded into Scoring)

These are the acquisition criteria. The scoring agent evaluates every listing against these:

| Criteria | Requirement |
|---|---|
| EBITDA Floor | $150,000+ annual (SDE or EBITDA) |
| Industry | Agnostic. Online/e-commerce preferred but open to all |
| Geography | US only: NV, TX, NC, AZ, UT, GA. Online businesses anywhere in US qualify |
| Purchase Price | Under $750K–$1M ideal. Flexible based on EBITDA multiple (2.5x–4x) |
| Deal Structure | Seller financing preferred. SBA if assets support it. $20K–$50K down |
| Owner Transition | Prefer owner stays for transition |
| Profitability | 3+ years consistent profitability preferred |
| Owner Dependency | Low to moderate |
| Customer Concentration | No single customer >25% of revenue |

---

## Scoring System (100 Points)

The Claude API call for scoring must use this exact rubric:

- **EBITDA / Cash Flow (25 pts):** 25 = $200K+ growing; 20 = $150-200K consistent; 15 = $150K+ volatile; 10 = near $150K unverified; 5 = unclear; 0 = below threshold
- **Price Reasonableness (20 pts):** 20 = ≤3x with seller financing; 15 = 3-3.5x likely financing; 10 = 3.5-4x unclear; 5 = >4x or no financing; 0 = overpriced/no data
- **Owner Dependency (15 pts):** 15 = semi-absentee; 10 = involved but has staff; 5 = owner IS the business; 0 = one-person no systems
- **Industry Stability (15 pts):** 15 = essential/recurring; 10 = stable moderate repeat; 5 = cyclical; 0 = declining
- **Geographic Fit (10 pts):** 10 = target state or online; 5 = adjacent/maybe remote; 0 = outside geography
- **Competitive Moat (10 pts):** 10 = strong brand/IP/contracts; 7 = moderate; 3 = low barriers; 0 = none
- **Deal Structure Fit (5 pts):** 5 = seller financing confirmed + SBA assets; 3 = likely; 1 = all cash; 0 = impossible

**Thresholds:** 70+ = PRIORITY, 50-69 = REVIEW, 30-49 = WATCHLIST, 0-29 = PASS

---

## Scraper Specifications

### BizBuySell Scraper (`scrapers/bizbuysell.py`)

- Base search URL: `https://www.bizbuysell.com/businesses-for-sale/`
- Filter parameters: state (NV, TX, NC, AZ, UT, GA), minimum cash flow ($150,000)
- Extract from each listing: title, asking price, revenue, cash flow, description, location, industry category, broker info, year established, employees, franchise status, real estate included, seller financing mentioned
- Handle pagination (25 listings per page typically)
- Respect rate limits: 2-3 second delay between requests
- Use realistic User-Agent headers
- Store raw HTML for debugging

### BizQuest Scraper (`scrapers/bizquest.py`)

- Base URL: `https://www.bizquest.com/`
- Same filter logic and extraction fields as BizBuySell
- Different HTML structure — parse accordingly

### BusinessBroker.net Scraper (`scrapers/businessbroker.py`)

- Base URL: `https://www.businessbroker.net/`
- Same approach, different DOM structure

### All Scrapers Must:
- Implement the `BaseScraper` abstract class
- Return `list[Business]` objects
- Handle network errors gracefully with retries (3 attempts, exponential backoff)
- Log every scrape run with count of listings found
- Deduplicate against existing listings in the database (by source_url)

---

## Scoring Engine Specifications (`scoring/scorer.py`)

- Takes a `Business` object, sends listing details to Claude API
- System prompt is loaded from `prompts/scoring_prompt.md`
- Claude returns structured JSON matching `ScoreBreakdown`
- Use `response_format` or parse JSON from Claude's response
- For any business scoring 70+, automatically trigger outreach drafting
- Rate limit: max 10 scoring calls per minute to manage API costs
- Cache scores — never re-score the same listing unless manually requested
- Log token usage for cost tracking

---

## Outreach Drafting Specifications (`outreach/drafter.py`)

- Only triggered for businesses scoring 70+
- Takes the `Business` object + `ScoreBreakdown` as context
- System prompt loaded from `prompts/outreach_prompt.md`
- Generates a personalized email under 150 words
- Tone: Professional but warm. Not corporate. Shows specific knowledge of their business.
- Buyer identity: Keyz is an entrepreneur and operator (background in performance, athletics, and coaching) looking to acquire and grow a business long-term, not flip it.
- Always ends with a simple ask: "Would you be open to a brief conversation?"

---

## Airtable Integration (`storage/airtable.py`)

### Table: Deal Pipeline

| Field | Type | Notes |
|---|---|---|
| Business Name | Single line text | From listing title |
| Source | Single select | bizbuysell, bizquest, businessbroker |
| Source URL | URL | Link to original listing |
| State | Single select | NV, TX, NC, AZ, UT, GA, Online, Other |
| Industry | Single line text | |
| Asking Price | Currency | |
| Revenue | Currency | |
| EBITDA / Cash Flow | Currency | |
| Agent Score | Number | 0-100 |
| Verdict | Single select | Priority, Review, Watchlist, Pass |
| Quick Take | Long text | AI summary |
| Red Flags | Long text | |
| Green Flags | Long text | |
| Missing Info | Long text | |
| Outreach Draft | Long text | AI-generated email |
| Pipeline Stage | Single select | Lead Identified, Outreach Sent, Owner Responded, NDA Signed, LOI Submitted, Due Diligence, Closed, Passed |
| Broker Name | Single line text | |
| Broker Email | Email | |
| Date Added | Date | Auto-set |
| Last Updated | Date | Auto-set |
| Notes | Long text | Manual notes |

### Operations:
- `add_deal(scored_deal: ScoredDeal)` — Insert new record
- `update_stage(record_id: str, stage: str)` — Move deal through pipeline
- `get_deals_by_verdict(verdict: str)` — Filter by score tier
- `check_exists(source_url: str) -> bool` — Dedup check
- Fallback to local SQLite if Airtable is not configured

---

## Pipeline Runner (`pipeline/runner.py`)

This is the main orchestrator. It runs the full cycle:

```
1. SCRAPE — Run all scrapers, collect new listings
2. DEDUP — Remove any listings already in the database
3. SCORE — Send each new listing to Claude for scoring
4. STORE — Save scored deals to Airtable (or SQLite)
5. DRAFT — Auto-generate outreach for 70+ scores
6. REPORT — Print/log summary of the run
```

### CLI Commands (via `main.py` using typer):

```bash
# Run the full pipeline once
python -m src.main run

# Run only scrapers (no scoring)
python -m src.main scrape

# Score a single listing by URL
python -m src.main score --url "https://bizbuysell.com/..."

# Run pipeline on a schedule (every 24 hours)
python -m src.main watch --interval 24

# Show pipeline stats
python -m src.main stats

# Export all priority deals to CSV
python -m src.main export --verdict priority
```

---

## Environment Variables (.env)

```
ANTHROPIC_API_KEY=sk-ant-...
AIRTABLE_API_KEY=pat...
AIRTABLE_BASE_ID=app...
AIRTABLE_TABLE_NAME=Deal Pipeline
LOG_LEVEL=INFO
SCRAPE_DELAY_SECONDS=3
MAX_SCORING_PER_MINUTE=10
```

---

## Build Order (Phase by Phase)

### Phase 1: Foundation
1. Set up project structure with pyproject.toml and dependencies
2. Build `config.py` with pydantic settings
3. Build `models.py` with all data models
4. Build `local_db.py` SQLite storage (so we can test without Airtable)

### Phase 2: Scrapers
5. Build `base.py` abstract scraper
6. Build `bizbuysell.py` scraper — this is the primary source, get it working first
7. Test with real listings, save sample data to `data/sample_listings.json`

### Phase 3: Scoring
8. Create `prompts/scoring_prompt.md` with the full scoring rubric
9. Build `scorer.py` that calls Claude API and returns `ScoreBreakdown`
10. Test scoring against sample listings

### Phase 4: Outreach
11. Create `prompts/outreach_prompt.md`
12. Build `drafter.py`
13. Test outreach generation for high-scoring deals

### Phase 5: Storage
14. Build `airtable.py` integration
15. Test full write/read cycle

### Phase 6: Pipeline + CLI
16. Build `runner.py` orchestrator
17. Build `main.py` CLI with all commands
18. End-to-end test: scrape → score → store → draft

### Phase 7: Polish
19. Add proper error handling and retries everywhere
20. Add deduplication
21. Add run scheduling
22. Write README with setup instructions

---

## Key Design Principles

1. **Modularity** — Each component works independently. Scrapers don't know about scoring. Scoring doesn't know about storage. The pipeline runner connects them.
2. **Fail gracefully** — If one scraper fails, the others still run. If Claude API is down, cache the unscored listings and retry later.
3. **Cost awareness** — Log every Claude API call with token count. The scoring prompt should be efficient. Don't re-score listings.
4. **Respect rate limits** — Delay between scrape requests. Throttle API calls. Don't get banned.
5. **Local first** — Everything works with SQLite locally. Airtable is an enhancement, not a dependency.
6. **Extensible** — Adding a new scraper means creating one file that implements `BaseScraper`. Adding a new scoring factor means updating the prompt and model.

---

## Important Notes

- This is a first acquisition tool. Prioritize simplicity and stability over growth potential when scoring.
- The buyer (Keyz) has $20K–$50K for down payment. Seller financing is critical.
- Target states: NV, TX, NC, AZ, UT, GA — plus any online/location-independent business.
- EBITDA floor is $150K. This is non-negotiable.
- When drafting outreach, never sound like a mass emailer. Each message must reference specific details about the business.
