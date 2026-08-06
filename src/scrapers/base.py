"""Abstract scraper interface with Playwright browser support."""

import abc
import random
import time
import uuid
from typing import Optional

from loguru import logger
from playwright.sync_api import sync_playwright, Browser, Page, BrowserContext
from playwright_stealth import Stealth

_stealth = Stealth(
    navigator_platform_override="MacIntel",
    navigator_vendor_override="Google Inc.",
)

from src.models import Business


class BaseScraper(abc.ABC):
    """Abstract base class for all business listing scrapers.

    Uses Playwright for browser-based scraping to bypass bot protection.
    Subclasses can also use API-based fetching by overriding _fetch.
    """

    SOURCE_NAME: str = ""
    BASE_URL: str = ""
    TIER: str = "marketplace"  # marketplace, offmarket, enrichment
    MAX_RETRIES: int = 3
    USE_PROXY: bool = False  # Set True for WAF-blocked sites

    def __init__(self, delay_seconds: float = 3.0, headless: bool = True):
        self.delay_seconds = delay_seconds
        self.headless = headless
        self._playwright = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None
        self.skip_urls: set[str] = set()  # URLs to skip (already in DB)

    def _get_proxy_config(self) -> Optional[dict]:
        """Get proxy config from settings if USE_PROXY is True."""
        if not self.USE_PROXY:
            return None
        from src.config import get_settings
        settings = get_settings()
        if not settings.proxy_configured:
            logger.warning(f"[{self.SOURCE_NAME}] Proxy required but not configured — skipping")
            return None
        # Add unique session ID so each scraper gets a sticky residential IP
        session_id = uuid.uuid4().hex[:8]
        username = f"{settings.smartproxy_user}-session-{self.SOURCE_NAME}{session_id}"
        return {
            "server": f"http://{settings.smartproxy_host}:{settings.smartproxy_port}",
            "username": username,
            "password": settings.smartproxy_pass,
        }

    def _start_browser(self) -> None:
        """Launch Playwright browser with stealth anti-detection."""
        if self._browser is None:
            self._playwright = sync_playwright().start()
            proxy_config = self._get_proxy_config()
            launch_args = [
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
                "--no-sandbox",
            ]
            launch_kwargs = {
                "headless": self.headless,
                "args": launch_args,
            }
            if proxy_config:
                launch_kwargs["proxy"] = proxy_config
                logger.info(f"[{self.SOURCE_NAME}] Using SmartProxy residential proxy")
            self._browser = self._playwright.chromium.launch(**launch_kwargs)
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

    def should_skip(self, url: str) -> bool:
        """Check if URL is already known (in DB) and should be skipped."""
        return url in self.skip_urls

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
                _stealth.apply_stealth_sync(page)
                response = page.goto(url, wait_until="domcontentloaded", timeout=45000)

                if response and response.status == 403:
                    # Check for Cloudflare challenge — wait for it to resolve
                    page.wait_for_timeout(5000)
                    html = page.content()
                    if "just a moment" in html.lower() or "cf-challenge" in html.lower():
                        logger.info(f"[{self.SOURCE_NAME}] Cloudflare challenge detected, waiting...")
                        page.wait_for_timeout(15000)
                        html = page.content()
                        if "just a moment" not in html.lower():
                            page.close()
                            return html
                    logger.warning(
                        f"[{self.SOURCE_NAME}] HTTP 403 for {url} "
                        f"(attempt {attempt}/{self.MAX_RETRIES})"
                    )
                    page.close()
                    continue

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
