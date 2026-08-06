"""CLI entry point for Acquisition Hunter."""

import csv
import io
import json
import sys
import time
from typing import Optional

import schedule
import typer
from loguru import logger

from src.config import get_settings

app = typer.Typer(
    name="acquisition-hunter",
    help="AI-powered business acquisition agent",
)


def _setup_logging() -> None:
    """Configure loguru logging."""
    settings = get_settings()
    logger.remove()
    logger.add(
        sys.stderr,
        level=settings.log_level,
        format="<green>{time:HH:mm:ss}</green> | <level>{level:<8}</level> | <cyan>{name}</cyan> — <level>{message}</level>",
    )
    logger.add(
        "data/acquisition_hunter.log",
        level="DEBUG",
        rotation="10 MB",
        retention="30 days",
    )


@app.command()
def run(
    max_pages: int = typer.Option(5, help="Max pages to scrape per source per state"),
) -> None:
    """Run the full pipeline: scrape -> score -> store -> draft."""
    _setup_logging()

    from src.pipeline.runner import PipelineRunner

    runner = PipelineRunner()
    summary = runner.run(max_pages=max_pages)

    typer.echo("\nPipeline run complete!")
    typer.echo(f"  Scraped: {summary['total_scraped']}")
    typer.echo(f"  New:     {summary['new_after_dedup']}")
    typer.echo(f"  Scored:  {summary['scored']}")
    typer.echo(f"  Priority deals with outreach: {summary['outreach_drafted']}")


@app.command()
def scrape(
    max_pages: int = typer.Option(5, help="Max pages to scrape per source per state"),
) -> None:
    """Run only scrapers (no scoring)."""
    _setup_logging()

    from src.pipeline.runner import PipelineRunner

    runner = PipelineRunner()
    new_listings = runner.scrape_only(max_pages=max_pages)

    typer.echo(f"\nScrape complete! {len(new_listings)} new listings stored.")


@app.command()
def score(
    url: str = typer.Option(..., help="URL of the listing to score"),
) -> None:
    """Score a single listing by URL."""
    _setup_logging()

    from src.pipeline.runner import PipelineRunner

    runner = PipelineRunner()
    deal = runner.score_single(url)

    if deal:
        typer.echo(f"\n{'=' * 60}")
        typer.echo(f"Title:    {deal.business.title}")
        typer.echo(f"Score:    {deal.score.total_score}/100")
        typer.echo(f"Verdict:  {deal.score.verdict.value.upper()}")
        typer.echo(f"{'=' * 60}")
        typer.echo(f"\nQuick Take: {deal.score.quick_take}")

        if deal.score.green_flags:
            typer.echo(f"\nGreen Flags:")
            for flag in deal.score.green_flags:
                typer.echo(f"  + {flag}")

        if deal.score.red_flags:
            typer.echo(f"\nRed Flags:")
            for flag in deal.score.red_flags:
                typer.echo(f"  - {flag}")

        if deal.score.missing_info:
            typer.echo(f"\nMissing Info:")
            for info in deal.score.missing_info:
                typer.echo(f"  ? {info}")

        typer.echo(f"\nNext Step: {deal.score.suggested_next_step}")

        if deal.outreach_draft:
            typer.echo(f"\n{'=' * 60}")
            typer.echo("OUTREACH DRAFT:")
            typer.echo(f"{'=' * 60}")
            typer.echo(deal.outreach_draft)
    else:
        typer.echo("Failed to score listing.", err=True)
        raise typer.Exit(code=1)


@app.command()
def watch(
    interval: int = typer.Option(24, help="Hours between pipeline runs"),
    max_pages: int = typer.Option(5, help="Max pages to scrape per source per state"),
) -> None:
    """Run pipeline on a schedule."""
    _setup_logging()

    from src.pipeline.runner import PipelineRunner

    runner = PipelineRunner()

    def _run_pipeline() -> None:
        try:
            runner.run(max_pages=max_pages)
        except Exception as e:
            logger.error(f"Pipeline run failed: {e}")

    # Run immediately, then schedule
    typer.echo(f"Starting watch mode (every {interval} hours). Press Ctrl+C to stop.")
    _run_pipeline()

    schedule.every(interval).hours.do(_run_pipeline)

    try:
        while True:
            schedule.run_pending()
            time.sleep(60)
    except KeyboardInterrupt:
        typer.echo("\nWatch mode stopped.")


@app.command()
def stats() -> None:
    """Show pipeline statistics."""
    _setup_logging()

    from src.storage.local_db import LocalDB
    from src.config import get_settings

    settings = get_settings()
    db = LocalDB(settings.get_sqlite_path())
    s = db.get_stats()

    typer.echo(f"\n{'=' * 40}")
    typer.echo("  ACQUISITION HUNTER — Pipeline Stats")
    typer.echo(f"{'=' * 40}")
    typer.echo(f"  Total listings:  {s['total_listings']}")
    typer.echo(f"  Scored:          {s['scored']}")
    typer.echo(f"  Unscored:        {s['unscored']}")
    typer.echo(f"  Average score:   {s['average_score']}")
    typer.echo(f"\n  By Verdict:")
    for verdict, count in s["by_verdict"].items():
        typer.echo(f"    {verdict:>10}: {count}")
    typer.echo(f"{'=' * 40}\n")


@app.command()
def export(
    verdict: Optional[str] = typer.Option(None, help="Filter by verdict (priority, review, watchlist, pass)"),
    output: str = typer.Option("deals_export.csv", help="Output CSV file path"),
) -> None:
    """Export deals to CSV."""
    _setup_logging()

    from src.storage.local_db import LocalDB
    from src.config import get_settings

    settings = get_settings()
    db = LocalDB(settings.get_sqlite_path())
    deals = db.export_deals(verdict=verdict)

    if not deals:
        typer.echo("No deals found matching criteria.")
        return

    # Write CSV
    fieldnames = [
        "title", "source", "source_url", "location_state", "industry",
        "asking_price", "revenue", "cash_flow", "total_score", "verdict",
        "quick_take", "pipeline_stage", "broker_name", "outreach_draft",
    ]

    with open(output, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(deals)

    typer.echo(f"Exported {len(deals)} deals to {output}")


@app.command()
def score_unscored() -> None:
    """Score all listings already in the database that haven't been scored yet."""
    _setup_logging()

    from datetime import datetime
    from src.storage.local_db import LocalDB
    from src.storage.airtable import AirtableStorage
    from src.scoring.scorer import Scorer
    from src.outreach.drafter import OutreachDrafter
    from src.models import ScoredDeal
    from src.config import get_settings

    settings = get_settings()
    db = LocalDB(settings.get_sqlite_path())
    scorer = Scorer()
    drafter = OutreachDrafter()

    from src.models import Business
    unscored_rows = db.get_unscored_listings()
    if not unscored_rows:
        typer.echo("No unscored listings in the database.")
        return

    # Convert dicts back to Business objects
    unscored = []
    for row in unscored_rows:
        try:
            raw = json.loads(row.get("raw_data") or "{}") if isinstance(row.get("raw_data"), str) else (row.get("raw_data") or {})
            unscored.append(Business(
                source=row["source"],
                source_url=row["source_url"],
                title=row["title"],
                asking_price=row.get("asking_price"),
                revenue=row.get("revenue"),
                cash_flow=row.get("cash_flow"),
                ebitda=row.get("ebitda"),
                industry=row.get("industry"),
                location_state=row.get("location_state"),
                location_city=row.get("location_city"),
                description=row.get("description") or "",
                broker_name=row.get("broker_name"),
                broker_email=row.get("broker_email"),
                year_established=row.get("year_established"),
                employees=row.get("employees"),
                is_franchise=row.get("is_franchise"),
                real_estate_included=row.get("real_estate_included"),
                seller_financing=row.get("seller_financing"),
                scraped_at=datetime.fromisoformat(row["scraped_at"]) if row.get("scraped_at") else datetime.utcnow(),
                raw_data=raw,
            ))
        except Exception as e:
            logger.warning(f"Could not reconstruct Business from row: {e}")

    typer.echo(f"\nScoring {len(unscored)} unscored listings...")

    # Connect Airtable if configured
    airtable = None
    if settings.airtable_configured:
        try:
            airtable = AirtableStorage()
            airtable.table.all(max_records=1)
            typer.echo("Airtable connected — deals will sync.")
        except Exception:
            airtable = None

    scored = 0
    priority = 0
    for business in unscored:
        try:
            score = scorer.score(business)
            deal = ScoredDeal(business=business, score=score, scored_at=datetime.utcnow())

            if score.total_score >= 70:
                deal.outreach_draft = drafter.draft(business, score)
                priority += 1

            db.add_deal(deal)
            if airtable:
                try:
                    airtable.add_deal(deal)
                except Exception as e:
                    logger.warning(f"Airtable sync failed for {business.title}: {e}")

            scored += 1
            if scored % 50 == 0:
                typer.echo(f"  Scored {scored}/{len(unscored)}...")

        except Exception as e:
            logger.error(f"Failed to score {business.title}: {e}")
            if "authentication_error" in str(e) or "invalid x-api-key" in str(e):
                typer.echo("API key error — stopping. Fix ANTHROPIC_API_KEY in .env", err=True)
                raise typer.Exit(1)

    typer.echo(f"\nDone!")
    typer.echo(f"  Scored:   {scored}")
    typer.echo(f"  Priority: {priority}")


@app.command()
def phantoms() -> None:
    """List PhantomBuster agents and their status."""
    _setup_logging()

    from src.scrapers.offmarket.phantombuster import PhantomBusterScraper

    scraper = PhantomBusterScraper()
    try:
        client = scraper._get_client()
        agents = scraper._fetch_agents(client)

        if not agents:
            typer.echo("\nNo Phantoms found. Set up a Phantom in your PhantomBuster dashboard first.")
            typer.echo("Recommended: 'LinkedIn Sales Navigator Search Export' or 'LinkedIn Search Export'")
            return

        typer.echo(f"\n{'=' * 60}")
        typer.echo(f"  PhantomBuster Agents ({len(agents)})")
        typer.echo(f"{'=' * 60}")
        for agent in agents:
            name = agent.get("name", "Unknown")
            agent_id = agent.get("id", "?")
            last_run = agent.get("lastEndedAt")
            typer.echo(f"  [{agent_id}] {name}")
            if last_run:
                typer.echo(f"           Last run: {last_run}")
        typer.echo()
    finally:
        scraper.cleanup()


@app.command()
def phantom_pull() -> None:
    """Pull latest results from all PhantomBuster agents into the pipeline."""
    _setup_logging()

    from src.scrapers.offmarket.phantombuster import PhantomBusterScraper
    from src.storage.local_db import LocalDB
    from src.config import get_settings

    settings = get_settings()
    db = LocalDB(settings.get_sqlite_path())
    scraper = PhantomBusterScraper()

    try:
        leads = scraper.scrape()
        if not leads:
            typer.echo("\nNo leads found. Make sure your Phantoms have run at least once.")
            return

        # Dedup and store
        new_count = 0
        for lead in leads:
            if not db.check_exists(lead.source_url):
                db.add_business(lead)
                new_count += 1

        typer.echo(f"\nPhantomBuster pull complete!")
        typer.echo(f"  Total leads:  {len(leads)}")
        typer.echo(f"  New leads:    {new_count}")
        typer.echo(f"  Duplicates:   {len(leads) - new_count}")
    finally:
        scraper.cleanup()


@app.command()
def search(
    keywords: str = typer.Option(..., help="Comma-separated keywords (e.g. 'hazardous waste,crime scene cleanup')"),
    max_pages: int = typer.Option(3, help="Max pages per keyword per source"),
    score_results: bool = typer.Option(False, "--score", help="Score results immediately"),
) -> None:
    """Search for businesses by keyword across all working scrapers."""
    _setup_logging()

    from datetime import datetime
    from src.storage.local_db import LocalDB
    from src.config import get_settings
    from src.scrapers.marketplace.businessbroker import BusinessBrokerScraper

    settings = get_settings()
    db = LocalDB(settings.get_sqlite_path())

    keyword_list = [k.strip() for k in keywords.split(",") if k.strip()]
    typer.echo(f"\nSearching for: {keyword_list}")
    typer.echo(f"Target states: {settings.target_states or 'All US'}")

    all_results = []

    # 1. BusinessBroker.net keyword search (working, supports keywords)
    typer.echo(f"\n--- BusinessBroker.net ---")
    bb_scraper = BusinessBrokerScraper(delay_seconds=settings.scrape_delay_seconds)
    try:
        results = bb_scraper.search_keyword(
            keywords=keyword_list,
            states=settings.target_states or None,
            max_pages=max_pages,
        )
        typer.echo(f"  Found: {len(results)} listings")
        all_results.extend(results)
    except Exception as e:
        typer.echo(f"  Error: {e}", err=True)
    finally:
        bb_scraper.cleanup()

    # 2. Filter against existing DB (dedup)
    known_urls = db.get_all_source_urls()
    new_results = [r for r in all_results if r.source_url not in known_urls]
    typer.echo(f"\nTotal found: {len(all_results)}")
    typer.echo(f"New (not in DB): {len(new_results)}")

    # 3. Store new results
    for listing in new_results:
        db.add_business(listing)

    typer.echo(f"Stored {len(new_results)} new listings.")

    # 4. Optionally score
    if score_results and new_results:
        from src.scoring.scorer import Scorer
        from src.outreach.drafter import OutreachDrafter
        from src.models import ScoredDeal
        from src.storage.airtable import AirtableStorage

        scorer = Scorer()
        drafter = OutreachDrafter()

        airtable = None
        if settings.airtable_configured:
            try:
                airtable = AirtableStorage()
                airtable.table.all(max_records=1)
            except Exception:
                airtable = None

        scored = 0
        priority = 0
        for business in new_results:
            try:
                score_result = scorer.score(business)
                deal = ScoredDeal(business=business, score=score_result, scored_at=datetime.utcnow())

                if score_result.total_score >= 70:
                    deal.outreach_draft = drafter.draft(business, score_result)
                    priority += 1

                db.add_deal(deal)
                if airtable:
                    try:
                        airtable.add_deal(deal)
                    except Exception as e:
                        logger.warning(f"Airtable sync failed: {e}")

                scored += 1
                typer.echo(f"  [{score_result.total_score}] {score_result.verdict.value.upper()} — {business.title}")

            except Exception as e:
                logger.error(f"Failed to score {business.title}: {e}")
                if "authentication_error" in str(e) or "invalid x-api-key" in str(e):
                    typer.echo("API key error — stopping.", err=True)
                    break

        typer.echo(f"\nScored: {scored}")
        typer.echo(f"Priority deals: {priority}")


@app.command()
def import_listing(
    url: str = typer.Option(..., help="URL of the listing"),
    title: str = typer.Option(..., help="Business title"),
    state: Optional[str] = typer.Option(None, help="State code (e.g. TX)"),
    price: Optional[float] = typer.Option(None, help="Asking price"),
    revenue: Optional[float] = typer.Option(None, help="Annual revenue"),
    cash_flow: Optional[float] = typer.Option(None, help="Cash flow / EBITDA"),
    industry: Optional[str] = typer.Option(None, help="Industry"),
    description: str = typer.Option("", help="Description"),
) -> None:
    """Manually import a listing into the database."""
    _setup_logging()

    from datetime import datetime
    from src.storage.local_db import LocalDB
    from src.config import get_settings
    from src.models import Business

    settings = get_settings()
    db = LocalDB(settings.get_sqlite_path())

    if db.check_exists(url):
        typer.echo(f"Already in database: {url}")
        return

    business = Business(
        source="manual",
        source_url=url,
        title=title,
        asking_price=price,
        revenue=revenue,
        cash_flow=cash_flow,
        industry=industry,
        location_state=state,
        description=description,
        scraped_at=datetime.utcnow(),
    )
    db.add_business(business)
    typer.echo(f"Imported: {title}")


if __name__ == "__main__":
    app()
