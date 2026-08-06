"""Pipeline orchestrator: scrape -> enrich -> dedup -> score -> store -> draft -> report."""

from datetime import datetime
from typing import Optional

from loguru import logger

from src.config import get_settings
from src.models import Business, ScoredDeal
from src.outreach.drafter import OutreachDrafter
from src.scoring.scorer import Scorer
from src.scrapers.registry import get_enabled_scrapers, get_scraper_by_name
from src.storage.local_db import LocalDB
from src.utils.dedup import Deduplicator


class PipelineRunner:
    """Orchestrates the full acquisition hunting pipeline."""

    def __init__(self):
        self.settings = get_settings()
        self.db = LocalDB(self.settings.get_sqlite_path())
        self.scorer = Scorer()
        self.drafter = OutreachDrafter()

    def run(self, max_pages: int = 5, tiers: Optional[list[str]] = None) -> dict:
        """Run the full pipeline: scrape -> enrich -> dedup -> score -> store -> draft.

        Args:
            max_pages: Max pages to scrape per source.
            tiers: Which scraper tiers to run. Defaults to ["marketplace"].

        Returns a summary dict of the run.
        """
        tiers = tiers or ["marketplace"]
        logger.info(f"=== Pipeline Run Starting (tiers: {tiers}) ===")
        start_time = datetime.utcnow()

        # 1. SCRAPE
        all_listings = self._scrape_all(max_pages=max_pages, tiers=tiers)
        logger.info(f"Step 1 — Scraped {len(all_listings)} total listings")

        # 1b. FILTERS — price, years established, service-only
        before_filter = len(all_listings)
        all_listings = self._apply_filters(all_listings)
        filtered_out = before_filter - len(all_listings)
        if filtered_out:
            logger.info(f"Step 1b — Filtered out {filtered_out} listings (price/age/type)")

        # 2. ENRICH
        all_listings = self._enrich_all(all_listings)
        logger.info(f"Step 2 — {len(all_listings)} listings after enrichment")

        # 3. DEDUP
        new_listings = self._dedup(all_listings)
        logger.info(f"Step 3 — {len(new_listings)} new listings after dedup")

        # 4. SCORE
        scored_deals = self._score_all(new_listings)
        logger.info(f"Step 4 — Scored {len(scored_deals)} listings")

        # 5. STORE
        self._store_all(scored_deals)
        logger.info(f"Step 5 — Stored {len(scored_deals)} deals")

        # 6. DRAFT outreach for priority deals
        priority_count = self._draft_outreach(scored_deals)
        logger.info(f"Step 6 — Drafted outreach for {priority_count} priority deals")

        # 7. REPORT
        summary = self._build_summary(all_listings, new_listings, scored_deals, priority_count, start_time)
        self._print_report(summary)

        logger.info("=== Pipeline Run Complete ===")
        return summary

    def scrape_only(self, max_pages: int = 5, tiers: Optional[list[str]] = None) -> list[Business]:
        """Run only the scraping step (no scoring)."""
        tiers = tiers or ["marketplace"]
        logger.info(f"=== Scrape-Only Run (tiers: {tiers}) ===")
        all_listings = self._scrape_all(max_pages=max_pages, tiers=tiers)
        new_listings = self._dedup(all_listings)

        # Store raw listings
        for listing in new_listings:
            self.db.add_business(listing)

        logger.info(f"Stored {len(new_listings)} new listings (unscored)")
        return new_listings

    def score_single(self, url: str) -> Optional[ScoredDeal]:
        """Score a single listing by URL. Scrapes first if not in DB."""
        logger.info(f"Scoring single listing: {url}")

        # Try scraping the URL directly with BizBuySell scraper as default
        scraper = get_scraper_by_name("bizbuysell", delay_seconds=self.settings.scrape_delay_seconds)
        if not scraper:
            logger.error("BizBuySell scraper not available")
            return None

        html = scraper._fetch(url)
        if not html:
            logger.error(f"Could not fetch {url}")
            return None

        business = scraper._parse_listing_page(html, url)
        scraper.cleanup()
        if not business:
            logger.error(f"Could not parse listing at {url}")
            return None

        score = self.scorer.score(business)
        deal = ScoredDeal(
            business=business,
            score=score,
            scored_at=datetime.utcnow(),
        )

        # Draft outreach if priority
        if score.total_score >= 70:
            deal.outreach_draft = self.drafter.draft(business, score)

        self.db.add_deal(deal)
        return deal

    def _apply_filters(self, listings: list[Business]) -> list[Business]:
        """Filter listings by price, years established, and business type."""
        import re
        from datetime import datetime

        max_price = self.settings.max_purchase_price
        min_years = self.settings.min_years_established
        current_year = datetime.utcnow().year
        no_inventory = self.settings.no_inventory

        # Keywords that signal inventory-heavy businesses
        inventory_keywords = [
            "inventory included", "inventory valued", "inventory worth",
            "wholesale", "retail store", "retail shop", "merchandise",
            "warehouse full", "stock included", "physical products",
            "manufacturing", "distributor",
        ]

        filtered = []
        for listing in listings:
            # Price filter
            if listing.asking_price and listing.asking_price > max_price:
                logger.debug(f"Filtered: {listing.title} — price ${listing.asking_price:,.0f} > ${max_price:,.0f}")
                continue

            # Year established filter (8+ years)
            if listing.year_established and (current_year - listing.year_established) < min_years:
                logger.debug(f"Filtered: {listing.title} — established {listing.year_established} (< {min_years} years)")
                continue

            # Inventory filter — check description for inventory signals
            if no_inventory and listing.description:
                desc_lower = listing.description.lower()
                has_inventory = any(kw in desc_lower for kw in inventory_keywords)
                if has_inventory:
                    logger.debug(f"Filtered: {listing.title} — inventory-heavy business")
                    continue

            filtered.append(listing)
        return filtered

    def _scrape_all(self, max_pages: int = 5, tiers: Optional[list[str]] = None) -> list[Business]:
        """Run all enabled scrapers and collect listings."""
        scrapers = get_enabled_scrapers(
            delay_seconds=self.settings.scrape_delay_seconds,
            tiers=tiers,
        )
        all_listings: list[Business] = []

        # Pre-load known URLs so scrapers can skip detail fetches for duplicates
        known_urls = self.db.get_all_source_urls()
        logger.info(f"Pre-dedup: {len(known_urls)} URLs already in database")

        for scraper in scrapers:
            try:
                scraper.skip_urls = known_urls
                listings = scraper.scrape(
                    states=self.settings.target_states,
                    min_cash_flow=self.settings.ebitda_floor,
                    max_pages=max_pages,
                )
                all_listings.extend(listings)
            except Exception as e:
                logger.error(f"Scraper {scraper.SOURCE_NAME} failed: {e}")
            finally:
                scraper.cleanup()

        return all_listings

    def _enrich_all(self, listings: list[Business]) -> list[Business]:
        """Enrich listings with D&B Hoovers / DataAxle data.

        Enriches ALL listings that have missing financial data (revenue, employees,
        industry) — not just off-market leads.
        """
        enrichers = get_enabled_scrapers(
            delay_seconds=1.0,
            tiers=["enrichment"],
        )

        if not enrichers:
            logger.info("No enrichment sources enabled — skipping")
            return listings

        # Pre-check which enrichers actually have credentials configured
        ready_enrichers = []
        for enricher in enrichers:
            if not hasattr(enricher, "enrich"):
                continue
            # Check DataAxle
            if hasattr(enricher, "api_key") and not enricher.api_key:
                logger.info(f"[{enricher.SOURCE_NAME}] No API credentials — skipping enrichment")
                continue
            # Check D&B (needs both key and secret)
            if hasattr(enricher, "api_secret") and (not enricher.api_key or not enricher.api_secret):
                logger.info(f"[{enricher.SOURCE_NAME}] No API credentials — skipping enrichment")
                continue
            ready_enrichers.append(enricher)

        if not ready_enrichers:
            logger.info("No enrichment sources have credentials configured — skipping")
            return listings

        enriched = []
        enriched_count = 0
        for listing in listings:
            needs_enrichment = (
                listing.revenue is None
                or listing.employees is None
                or listing.industry is None
                or listing.year_established is None
            )
            if needs_enrichment:
                for enricher in ready_enrichers:
                    try:
                        listing = enricher.enrich(listing)
                        enriched_count += 1
                    except Exception as e:
                        logger.error(f"Enrichment failed ({enricher.SOURCE_NAME}): {e}")
            enriched.append(listing)

        if enriched_count:
            logger.info(f"Enriched {enriched_count} listings via {len(enrichers)} sources")
        return enriched

    def _dedup(self, listings: list[Business]) -> list[Business]:
        """Deduplicate listings against database."""
        known_urls = self.db.get_all_source_urls()
        deduplicator = Deduplicator(known_urls)
        return deduplicator.filter_new(listings)

    def _score_all(self, listings: list[Business]) -> list[ScoredDeal]:
        """Score all listings."""
        scored_deals: list[ScoredDeal] = []
        auth_failed = False

        for listing in listings:
            try:
                score = self.scorer.score(listing)
                deal = ScoredDeal(
                    business=listing,
                    score=score,
                    scored_at=datetime.utcnow(),
                )
                scored_deals.append(deal)
            except Exception as e:
                error_str = str(e)
                logger.error(f"Failed to score {listing.title}: {e}")
                # Fail fast on auth errors — no point trying remaining listings
                if "authentication_error" in error_str or "invalid x-api-key" in error_str:
                    if not auth_failed:
                        auth_failed = True
                        logger.error("API key is invalid — stopping scoring. Fix ANTHROPIC_API_KEY in .env")
                        break

        return scored_deals

    def _store_all(self, deals: list[ScoredDeal]) -> None:
        """Store all scored deals."""
        # Try Airtable once — if it fails, skip for all remaining deals
        airtable = None
        if self.settings.airtable_configured:
            try:
                from src.storage.airtable import AirtableStorage
                airtable = AirtableStorage()
                # Quick connectivity check
                airtable.table.all(max_records=1)
                logger.info("Airtable connected — will sync deals")
            except Exception as e:
                logger.warning(f"Airtable unavailable — using SQLite only: {e}")
                airtable = None

        for deal in deals:
            try:
                self.db.add_deal(deal)
                if airtable:
                    try:
                        record_id = airtable.add_deal(deal)
                        deal.airtable_record_id = record_id
                    except Exception as e:
                        logger.warning(f"Airtable sync failed for {deal.business.title}: {e}")
            except Exception as e:
                logger.error(f"Failed to store deal {deal.business.title}: {e}")

    def _draft_outreach(self, deals: list[ScoredDeal]) -> int:
        """Draft outreach emails for priority deals (70+ score)."""
        priority_deals = [d for d in deals if d.score.total_score >= 70]
        count = 0

        for deal in priority_deals:
            try:
                email = self.drafter.draft(deal.business, deal.score)
                deal.outreach_draft = email
                # Update in storage
                self.db.add_deal(deal)
                count += 1
            except Exception as e:
                logger.error(f"Failed to draft outreach for {deal.business.title}: {e}")

        return count

    def _build_summary(
        self,
        all_listings: list[Business],
        new_listings: list[Business],
        scored_deals: list[ScoredDeal],
        priority_count: int,
        start_time: datetime,
    ) -> dict:
        """Build a run summary."""
        verdicts = {"priority": 0, "review": 0, "watchlist": 0, "pass": 0}
        for deal in scored_deals:
            verdicts[deal.score.verdict.value] += 1

        return {
            "total_scraped": len(all_listings),
            "new_after_dedup": len(new_listings),
            "scored": len(scored_deals),
            "outreach_drafted": priority_count,
            "by_verdict": verdicts,
            "started_at": start_time.isoformat(),
            "completed_at": datetime.utcnow().isoformat(),
        }

    @staticmethod
    def _print_report(summary: dict) -> None:
        """Print a human-readable run report."""
        logger.info("--- Run Summary ---")
        logger.info(f"Total scraped:     {summary['total_scraped']}")
        logger.info(f"New (after dedup): {summary['new_after_dedup']}")
        logger.info(f"Scored:            {summary['scored']}")
        logger.info(f"Outreach drafted:  {summary['outreach_drafted']}")
        logger.info(f"Verdicts:")
        for verdict, count in summary["by_verdict"].items():
            logger.info(f"  {verdict:>10}: {count}")
