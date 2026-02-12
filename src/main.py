"""CLI entry point for Acquisition Hunter."""

import csv
import io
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


if __name__ == "__main__":
    app()
