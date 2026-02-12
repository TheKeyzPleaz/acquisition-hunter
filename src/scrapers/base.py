"""Abstract scraper interface with Playwright browser support."""

import abc
import random
import time
from typing import Optional

from loguru import logger
from playwright.sync_api import sync_playwright, Browser, Page, BrowserContext

from src.models import Business

# JavaScript to remove headless browser fingerprints
_STEALTH_JS = """
// Override navigator.webdriver
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});

// Override chrome runtime
window.chrome = {runtime: {}, loadTimes: function(){}, csi: function(){}, app: {}};

// Override permissions query
const originalQuery = window.navigator.permissions.query;
window.navigator.permissions.query = (parameters) =>
    parameters.name === 'notifications'
        ? Promise.resolve({state: Notification.permission})
        : originalQuery(parameters);

// Override plugins to look like real Chrome
Object.defineProperty(navigator, 'plugins', {
    get: () => [1, 2, 3, 4, 5],
});

// Override languages
Object.defineProperty(navigator, 'languages', {
    get: () => ['en-US', 'en'],
});

// Remove Playwright-injected properties
delete window.__playwright;
delete window.__pw_manual;
"""


class BaseScraper(abc.ABC):
    """Abstract base class for all business listing scrapers.

    Uses Playwright for browser-based scraping to bypass bot protection.
    Subclasses can also use API-based fetching by overriding _fetch.
    """

    SOURCE_NAME: str = ""
    BASE_URL: str = ""
    TIER: str = "marketplace"  # marketplace, offmarket, enrichment
    MAX_RETRIES: int = 3

    def __init__(self, delay_seconds: float = 3.0, headless: bool = True):
        self.delay_seconds = delay_seconds
        self.headless = headless
        self._playwright = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None

    def _start_browser(self) -> None:
        """Launch Playwright browser with stealth anti-detection."""
        if self._browser is None:
            self._playwright = sync_playwright().start()
            self._browser = self._playwright.chromium.launch(
                headless=self.headless,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--disable-dev-shm-usage",
                    "--no-sandbox",
                ],
            )
            self._context = self._browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
                viewport={"width": 1920, "height": 1080},
                locale="en-US",
                extra_http_headers={
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
                    "Accept-Language": "en-US,en;q=0.9",
                    "Accept-Encoding": "gzip, deflate, br",
                    "Sec-Fetch-Dest": "document",
                    "Sec-Fetch-Mode": "navigate",
                    "Sec-Fetch-Site": "none",
                    "Sec-Fetch-User": "?1",
                    "Upgrade-Insecure-Requests": "1",
                    "Cache-Control": "max-age=0",
                },
            )
            # Inject stealth JS on every new page
            self._context.add_init_script(_STEALTH_JS)

    def _stop_browser(self) -> None:
        """Close Playwright browser."""
        if self._context:
            self._context.close()
            self._context = None
        if self._browser:
            self._browser.close()
            self._browser = None
        if self._playwright:
            self._playwright.stop()
            self._playwright = None

    @abc.abstractmethod
    def scrape(
        self,
        states: Optional[list[str]] = None,
        min_cash_flow: Optional[float] = None,
        max_pages: int = 5,
    ) -> list[Business]:
        """Scrape listings and return Business objects."""
        ...

    @abc.abstractmethod
    def _parse_listing_page(self, html: str, url: str) -> Optional[Business]:
        """Parse a single listing detail page into a Business object."""
        ...

    @abc.abstractmethod
    def _parse_search_results(self, html: str) -> list[str]:
        """Parse search results page and return listing URLs."""
        ...

    def _random_delay(self) -> None:
        """Human-like random delay between requests."""
        jitter = random.uniform(0.5, 1.5)
        time.sleep(self.delay_seconds * jitter)

    def _fetch(self, url: str) -> Optional[str]:
        """Fetch a URL using Playwright with retries and rate limiting.

        Returns HTML content or None on failure.
        """
        self._start_browser()

        for attempt in range(1, self.MAX_RETRIES + 1):
            page: Optional[Page] = None
            try:
                self._random_delay()
                page = self._context.new_page()
                response = page.goto(url, wait_until="domcontentloaded", timeout=45000)

                if response and response.status >= 400:
                    logger.warning(
                        f"[{self.SOURCE_NAME}] HTTP {response.status} for {url} "
                        f"(attempt {attempt}/{self.MAX_RETRIES})"
                    )
                    if response.status == 429:
                        time.sleep(self.delay_seconds * (2 ** attempt))
                    page.close()
                    continue

                # Simulate human-like page load wait
                page.wait_for_timeout(random.randint(1500, 3000))
                html = page.content()
                page.close()
                return html

            except Exception as e:
                logger.warning(
                    f"[{self.SOURCE_NAME}] Error fetching {url}: {e} "
                    f"(attempt {attempt}/{self.MAX_RETRIES})"
                )
                if page and not page.is_closed():
                    page.close()
                time.sleep(self.delay_seconds * attempt)

        logger.error(f"[{self.SOURCE_NAME}] Failed to fetch {url} after {self.MAX_RETRIES} attempts")
        return None

    def _log_results(self, listings: list[Business]) -> None:
        """Log scrape run summary."""
        logger.info(
            f"[{self.SOURCE_NAME}] Scrape complete: {len(listings)} listings found"
        )

    def cleanup(self) -> None:
        """Clean up browser resources. Call when done scraping."""
        self._stop_browser()

    def __del__(self):
        self._stop_browser()


class APIBaseScraper(BaseScraper):
    """Base class for scrapers that use REST APIs instead of browser scraping."""

    def _fetch(self, url: str) -> Optional[str]:
        """Fetch a URL using httpx (for API-based scrapers)."""
        import httpx

        headers = {
            "User-Agent": "AcquisitionHunter/1.0",
            "Accept": "application/json",
        }

        for attempt in range(1, self.MAX_RETRIES + 1):
            try:
                time.sleep(self.delay_seconds)
                with httpx.Client(headers=headers, follow_redirects=True, timeout=30) as client:
                    response = client.get(url)
                    response.raise_for_status()
                    return response.text
            except httpx.HTTPStatusError as e:
                logger.warning(
                    f"[{self.SOURCE_NAME}] HTTP {e.response.status_code} for {url} "
                    f"(attempt {attempt}/{self.MAX_RETRIES})"
                )
                if e.response.status_code == 429:
                    time.sleep(self.delay_seconds * (2 ** attempt))
            except httpx.RequestError as e:
                logger.warning(
                    f"[{self.SOURCE_NAME}] Request error for {url}: {e} "
                    f"(attempt {attempt}/{self.MAX_RETRIES})"
                )
                time.sleep(self.delay_seconds * attempt)

        logger.error(f"[{self.SOURCE_NAME}] Failed to fetch {url} after {self.MAX_RETRIES} attempts")
        return None

    def _fetch_json(self, url: str, headers: Optional[dict] = None) -> Optional[dict]:
        """Fetch JSON from an API endpoint."""
        import json
        import httpx

        req_headers = {"Accept": "application/json"}
        if headers:
            req_headers.update(headers)

        for attempt in range(1, self.MAX_RETRIES + 1):
            try:
                time.sleep(self.delay_seconds)
                with httpx.Client(headers=req_headers, follow_redirects=True, timeout=30) as client:
                    response = client.get(url)
                    response.raise_for_status()
                    return response.json()
            except (httpx.HTTPStatusError, httpx.RequestError, json.JSONDecodeError) as e:
                logger.warning(
                    f"[{self.SOURCE_NAME}] API error for {url}: {e} "
                    f"(attempt {attempt}/{self.MAX_RETRIES})"
                )
                time.sleep(self.delay_seconds * attempt)

        return None

    def _start_browser(self) -> None:
        pass  # API scrapers don't need a browser

    def _stop_browser(self) -> None:
        pass
