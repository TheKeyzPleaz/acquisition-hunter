# ADDENDUM: Deep Source List for Acquisition Hunter

> **Paste this into Claude Code and tell it:**
> "Update the CLAUDE.md and scraper architecture to support ALL of these data sources. Build them as modular scrapers that all implement BaseScraper. Prioritize Tier 1 first, then Tier 2, then Tier 3."

---

## Tier 1: Business-for-Sale Marketplaces (Listed/On-Market Deals)

These are where businesses are actively listed for sale. The agent scrapes ALL of them.

| # | Source | URL | Notes |
|---|---|---|---|
| 1 | **BizBuySell** | bizbuysell.com | Largest marketplace. 45K+ listings. Filters by state, cash flow, price. |
| 2 | **BizQuest** | bizquest.com | Owned by same parent as BizBuySell. Different listings surface here. |
| 3 | **BusinessBroker.net** | businessbroker.net | Broker-heavy. Good for main street businesses. |
| 4 | **BusinessesForSale.com** | us.businessesforsale.com | 58K+ US listings. International parent company, strong US presence. |
| 5 | **Flippa** | flippa.com | Online businesses — SaaS, e-commerce, content sites, apps. Has API. |
| 6 | **Empire Flippers** | empireflippers.com/marketplace | Curated, vetted online businesses. Higher quality, verified financials. |
| 7 | **Acquire.com** | acquire.com | SaaS and tech businesses. Vetted listings with live metrics. |
| 8 | **SMB.co** | smb.co | AI-matched marketplace. Main street + mid-market. Growing fast. |
| 9 | **LoopNet** | loopnet.com | Businesses with real estate components. Good for asset-heavy deals. |
| 10 | **DealStream** | dealstream.com | Business opportunities, franchise resales, distressed assets. |
| 11 | **MicroAcquire** (now Acquire.com) | acquire.com | Redirect — same as #7 but some old listings still indexed separately. |
| 12 | **Quiet Light** | quietlight.com | Premium online business brokerage. SaaS, e-commerce, content. |
| 13 | **FE International** | feinternational.com | SaaS and tech-focused M&A advisory. Curated listings. |
| 14 | **Latonas** | latonas.com | Online businesses — SaaS, marketplaces, content. |
| 15 | **Website Closers** | websiteclosers.com | E-commerce and Amazon FBA businesses. |
| 16 | **Transworld Business Advisors** | tworld.com | Franchise-heavy but also main street businesses. |
| 17 | **Sunbelt Business Brokers** | sunbeltnetwork.com | Largest brokerage network in the world. Tons of listings by state. |
| 18 | **Murphy Business Sales** | murphybusiness.com | National brokerage, strong in Southeast (aligns with your states). |
| 19 | **VR Business Brokers** | vrbusinessbrokers.com | Nationwide franchise brokerage network. |
| 20 | **ClearlyAcquired** | clearlyacquired.com | AI-driven acquisition marketplace and financing platform. |

### Scraper Notes for Tier 1:
- Each marketplace has different DOM structures — each needs its own scraper class
- Flippa and Acquire.com have APIs — use those instead of scraping where available
- Empire Flippers requires account creation to see listings — use Playwright with login automation
- All scrapers must implement `BaseScraper` and return `list[Business]`
- Filter by: target states (NV, TX, NC, AZ, UT, GA), cash flow $150K+, online businesses anywhere in US
- Deduplicate across sources — same business often listed on 3-4 sites

---

## Tier 2: Off-Market / Private Company Data Sources

This is where Sarah Moore found EggCartons.com. These are businesses NOT actively for sale — you're prospecting owners directly. This is the deep play.

| # | Source | URL | What It Provides | Access Method |
|---|---|---|---|---|
| 21 | **Secretary of State databases (6 states)** | See links below | Active LLCs, Corps, formation dates, registered agents, addresses | Scrape each state portal with Playwright |
| 22 | **OpenCorporates** | opencorporates.com | Aggregated corporate filings from all 50 states | API (free tier available) |
| 23 | **Data Axle (InfoUSA)** | data-axle.com | Private company data, revenue estimates, employee counts, SIC codes | Paid API / trial |
| 24 | **D&B Hoovers** | hoovers.com | What Sarah Moore used. Private company financials, contacts, org charts | Paid subscription / trial |
| 25 | **Grata** | grata.com | AI-powered private company search engine. 16M+ businesses. Search by business model, not just keywords | Paid — but has trial |
| 26 | **SourceScrub** | sourcescrub.com | Private company market mapping. 15M+ profiles. Conference/trade show attendees | Paid |
| 27 | **PitchBook** | pitchbook.com | Most comprehensive PE/VC/M&A database. Overkill for now but powerful later | Expensive — institutional |
| 28 | **Cobalt Intelligence** | cobaltintelligence.com | Unified API for all 50 Secretary of State portals | API — pay per query |
| 29 | **Apify Business Entity Search** | apify.com/openactor/business-entity-search | Pre-built scraper for SoS databases | API — pay per query |
| 30 | **Google Maps / Yelp** | maps.google.com / yelp.com | Service businesses with high reviews + years in business = stable cash flow signal | Scrape with Playwright |

### Secretary of State Portal Links (Your 6 Target States):
| State | SoS Business Search URL |
|---|---|
| **Nevada** | https://esos.nv.gov/EntitySearch/OnlineEntitySearch |
| **Texas** | https://mycpa.cpa.state.tx.us/coa/ (also: SOS direct search) |
| **North Carolina** | https://www.sosnc.gov/online_services/search/by_title/_Business_Registration |
| **Arizona** | https://ecorp.azcc.gov/EntitySearch/Index |
| **Utah** | https://secure.utah.gov/bes/ |
| **Georgia** | https://ecorp.sos.ga.gov/BusinessSearch |

### Off-Market Prospecting Logic:
The agent should:
1. Pull active businesses from SoS databases in your 6 states
2. Filter by: formation date (3+ years old = established), entity type (LLC, Corp)
3. Enrich with revenue/employee estimates from Data Axle or Google Maps data
4. Score using the same 100-point model (with limited data, score conservatively)
5. For businesses scoring 50+, generate cold outreach emails
6. Track all prospecting in the same Airtable pipeline with source = "off-market"

---

## Tier 3: Deal Flow Communities & Aggregators

Not scrapable — but the agent should remind you to check these and can help you analyze any deals you paste from them.

| # | Source | URL | What It Provides |
|---|---|---|---|
| 31 | **SearchFunder** | searchfunder.com | ETA community. Deal flow shared among search fund operators |
| 32 | **Acquisition Lab** | acquisitionlab.com | Structured program with coaching, deal sourcing, and community |
| 33 | **Axial** | axial.net | Lower middle market deal network. Brokers post deals for qualified buyers |
| 34 | **IBBA (International Business Brokers Association)** | ibba.org | Find brokers in your target states. Build relationships |
| 35 | **BizBen** | bizben.com | California-focused but has nationwide listings |
| 36 | **DealNexus** | dealnexus.com | M&A deal flow platform for advisors and buyers |
| 37 | **Kairo Data** | kairodata.com | Subscription-based off-market business listings. No commission model |
| 38 | **MidStreet** | midstreet.com | Brokerage focused on seller-financed main street businesses |
| 39 | **Viking Mergers & Acquisitions** | vikingmergers.com | Southeast-focused brokerage (strong in NC, GA — your target states) |
| 40 | **Synergy Business Brokers** | synergybusinessbrokers.com | National brokerage with online portal |

---

## Architecture Update for Claude Code

Tell Claude Code to restructure the scrapers like this:

```
src/scrapers/
├── __init__.py
├── base.py                    # Abstract BaseScraper
├── registry.py                # Scraper registry — enable/disable sources
├── marketplace/               # Tier 1: On-market listings
│   ├── __init__.py
│   ├── bizbuysell.py
│   ├── bizquest.py
│   ├── businessbroker.py
│   ├── businessesforsale.py
│   ├── flippa.py
│   ├── empire_flippers.py
│   ├── acquire.py
│   ├── smb.py
│   ├── loopnet.py
│   ├── dealstream.py
│   ├── quiet_light.py
│   ├── fe_international.py
│   ├── latonas.py
│   ├── website_closers.py
│   ├── transworld.py
│   ├── sunbelt.py
│   ├── murphy.py
│   ├── vr_brokers.py
│   └── clearly_acquired.py
├── offmarket/                 # Tier 2: Off-market prospecting
│   ├── __init__.py
│   ├── sos_nevada.py
│   ├── sos_texas.py
│   ├── sos_north_carolina.py
│   ├── sos_arizona.py
│   ├── sos_utah.py
│   ├── sos_georgia.py
│   ├── opencorporates.py
│   ├── google_maps.py
│   └── yelp.py
└── enrichment/                # Data enrichment layer
    ├── __init__.py
    ├── data_axle.py
    └── cobalt_intelligence.py
```

### Scraper Registry (`registry.py`):
```python
# Each scraper can be enabled/disabled via config
# This lets you start with 3-5 scrapers and expand over time
ENABLED_SCRAPERS = {
    "marketplace": [
        "bizbuysell",
        "bizquest", 
        "businessbroker",
        "businessesforsale",
        "flippa",
        # Add more as you build them
    ],
    "offmarket": [
        # "sos_nevada",
        # "sos_texas",
        # Enable these when ready
    ],
    "enrichment": [
        # "data_axle",
        # Enable when you have API keys
    ]
}
```

### Build Priority Order:
1. **First:** BizBuySell, BizQuest, BusinessBroker.net, BusinessesForSale.com (Playwright-based)
2. **Second:** Flippa (API), Acquire.com (API), Empire Flippers (Playwright + login)
3. **Third:** All remaining Tier 1 marketplace scrapers
4. **Fourth:** Secretary of State scrapers for your 6 states
5. **Fifth:** Google Maps / Yelp enrichment for off-market leads
6. **Sixth:** Data Axle / Cobalt Intelligence API integrations

---

## Updated Pipeline Flow

```
1. SCRAPE    — Run ALL enabled scrapers (marketplace + offmarket)
2. ENRICH    — For off-market leads, pull revenue/employee estimates
3. DEDUP     — Remove duplicates across ALL sources (by business name + state + fuzzy match)
4. SCORE     — Send each new listing to Claude for scoring against buy box
5. STORE     — Save scored deals to Airtable with source tracking
6. DRAFT     — Auto-generate outreach for 70+ scores
7. REPORT    — Daily summary: new deals by source, top scores, pipeline stats
```

This gives you 40+ sources feeding a single pipeline. That's deeper than what Sarah Moore's 50 interns had access to.
