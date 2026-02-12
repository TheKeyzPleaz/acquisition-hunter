"""Deduplication logic for business listings."""

from loguru import logger

from src.models import Business


class Deduplicator:
    """Deduplicates listings against known source URLs."""

    def __init__(self, known_urls: set[str]):
        self.known_urls = known_urls

    def filter_new(self, listings: list[Business]) -> list[Business]:
        """Return only listings not already in the database.

        Also deduplicates within the batch itself.
        """
        new_listings = []
        seen_in_batch: set[str] = set()

        for listing in listings:
            if listing.source_url in self.known_urls:
                continue
            if listing.source_url in seen_in_batch:
                continue
            seen_in_batch.add(listing.source_url)
            new_listings.append(listing)

        filtered_count = len(listings) - len(new_listings)
        if filtered_count > 0:
            logger.info(f"Dedup: filtered {filtered_count} duplicates, {len(new_listings)} new listings")
        else:
            logger.info(f"Dedup: all {len(new_listings)} listings are new")

        return new_listings
