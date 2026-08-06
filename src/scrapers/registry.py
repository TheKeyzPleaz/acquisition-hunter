"""Scraper registry — enable/disable sources via config."""

from typing import Optional

from loguru import logger

from src.scrapers.base import BaseScraper


# Default enabled scrapers by tier
ENABLED_SCRAPERS: dict[str, list[str]] = {
    "marketplace": [
        # Working scrapers (10 active)
        "quiet_light",
        "empire_flippers",
        "website_closers",
        "flippa",
        "businessbroker",
        "murphy",
        "latonas",              # Fixed: URL pattern + .numbers selector
        "vr_brokers",           # Fixed: regional sub-domain listing URLs
        "transworld",           # Fixed: GraphQL backend, Playwright rendering
        # WAF-blocked — need CAPTCHA solving service (2Captcha/CapMonster)
        # or scraping API (ScrapingBee/Zenrows). Residential proxy + stealth
        # is NOT enough — Akamai/Cloudflare Turnstile detect headless browsers.
        # "bizbuysell",         # Akamai WAF + CAPTCHA
        # "bizquest",           # Akamai WAF + CAPTCHA
        # "loopnet",            # CoStar WAF
        # "dealstream",         # Cloudflare Turnstile
        # "sunbelt",            # Cloudflare Turnstile
        # "businessesforsale",  # WAF
        # Dropped (login/auth gated):
        # "acquire",            # Login-gated (app.acquire.com)
        # "smb",                # Login-gated dashboard
        # "fe_international",   # Listings behind contact form
        # "clearly_acquired",   # Login-gated (app.clearlyacquired.com)
    ],
    "offmarket": [
        # Secretary of State business registries (target: TX, NC, NV)
        "sos_nevada",
        "sos_texas",
        # PhantomBuster LinkedIn prospecting
        "phantombuster",        # LinkedIn Sales Navigator / Search Export
        # Disabled (not in target states or blocked)
        # "sos_arizona",        # Not in target states
        # "sos_utah",           # Not in target states
        # "sos_north_carolina",  # 403
        # "sos_georgia",         # 403
        # "opencorporates",      # 401 needs API key
        # "google_maps",
        # "yelp",                # 403
    ],
    "enrichment": [
        # Free enrichment (Google Places — $200/mo free credit)
        "google_places",
        # Paid enrichment APIs
        "data_axle",
        "dnb_hoovers",
        # "cobalt_intelligence",
    ],
}


# Registry mapping source names to scraper classes
_SCRAPER_REGISTRY: dict[str, type] = {}


def register_scraper(cls: type) -> type:
    """Decorator to register a scraper class."""
    _SCRAPER_REGISTRY[cls.SOURCE_NAME] = cls
    return cls


def _ensure_registered() -> None:
    """Import all scraper modules to trigger registration."""
    if _SCRAPER_REGISTRY:
        return

    # Tier 1: Marketplace
    from src.scrapers.marketplace import (  # noqa: F401
        bizbuysell, bizquest, businessbroker, businessesforsale,
        flippa, empire_flippers, acquire, smb, loopnet, dealstream,
        quiet_light, fe_international, latonas, website_closers,
        transworld, sunbelt, murphy, vr_brokers, clearly_acquired,
    )
    # Tier 2: Off-market
    from src.scrapers.offmarket import (  # noqa: F401
        sos_nevada, sos_texas, sos_north_carolina, sos_arizona,
        sos_utah, sos_georgia, opencorporates, google_maps, yelp_scraper,
        phantombuster,
    )
    # Tier 3: Enrichment
    from src.scrapers.enrichment import (  # noqa: F401
        data_axle, cobalt_intelligence, dnb_hoovers, google_places,
    )


def get_enabled_scrapers(
    delay_seconds: float = 3.0,
    tiers: Optional[list[str]] = None,
) -> list[BaseScraper]:
    """Get instances of all enabled scrapers.

    Args:
        delay_seconds: Delay between requests.
        tiers: Which tiers to include. Defaults to all.

    Returns:
        List of scraper instances.
    """
    _ensure_registered()

    tiers = tiers or list(ENABLED_SCRAPERS.keys())
    scrapers = []

    for tier in tiers:
        enabled = ENABLED_SCRAPERS.get(tier, [])
        for name in enabled:
            cls = _SCRAPER_REGISTRY.get(name)
            if cls:
                scrapers.append(cls(delay_seconds=delay_seconds))
            else:
                logger.warning(f"Scraper '{name}' is enabled but not registered")

    logger.info(f"Loaded {len(scrapers)} scrapers from tiers: {tiers}")
    return scrapers


def get_scraper_by_name(name: str, delay_seconds: float = 3.0) -> Optional[BaseScraper]:
    """Get a single scraper by source name."""
    _ensure_registered()
    cls = _SCRAPER_REGISTRY.get(name)
    if cls:
        return cls(delay_seconds=delay_seconds)
    return None


def list_scrapers() -> dict[str, list[str]]:
    """List all registered scrapers grouped by tier."""
    _ensure_registered()
    result: dict[str, list[str]] = {"marketplace": [], "offmarket": [], "enrichment": []}
    for name, cls in _SCRAPER_REGISTRY.items():
        tier = getattr(cls, "TIER", "marketplace")
        result.setdefault(tier, []).append(name)
    return result
